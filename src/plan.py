"""Planning engine: inputs -> cleaned receipts -> PAB -> shortages -> causes -> mitigations.

The engine reads ONLY data/<scale>/input. It never opens ground_truth/.

Usage:
  python -m src.plan --data data/starter
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from .config import week_index as WI
from .config import week_label as WL
from .tableio import read_table, write_table

H = C.HORIZON_WEEKS
PULL_AHEAD = C.PULL_AHEAD_WEEKS


# =============================================================================
# core arithmetic (pure, unit-tested by hand-worked examples)
# =============================================================================
def roll_pab(on_hand, firm, prod, indep, dep, fence_week, moq=0, case=1, cap_remaining=None):
    """Roll the projected available balance forward week by week.

    All arrays are length H, index 0 = week 1. Weeks >= fence_week are beyond
    the lead-time fence, so the engine may add a planned order arriving that
    week (qty >= moq, rounded up to case size, limited by cap_remaining).
    cap_remaining (if given) is decremented in place.
    Returns dict of arrays plus a list of planned orders.
    """
    n = len(indep)
    opening = np.zeros(n)
    planned = np.zeros(n)
    closing = np.zeros(n)
    orders = []
    bal = float(on_hand)
    for i in range(n):
        week = i + 1
        opening[i] = bal
        projected = bal + firm[i] + prod[i] - indep[i] - dep[i]
        if projected < 0 and week >= fence_week and moq > 0:
            required = -projected
            qty = float(int(np.ceil(max(required, moq) / case) * case))
            capped = False
            slot = i
            if cap_remaining is not None and cap_remaining[i] < qty:
                # pull ahead: use spare capacity in up to PULL_AHEAD earlier weeks
                # beyond the fence, building stock early instead of running short
                for j in range(i - 1, max(fence_week - 2, i - 1 - PULL_AHEAD), -1):
                    if cap_remaining[j] >= qty:
                        slot = j
                        break
                else:
                    capped = True
                    avail = float(int(max(cap_remaining[i], 0) // case) * case)
                    qty = avail if avail >= moq else 0.0
            if cap_remaining is not None:
                cap_remaining[slot] -= qty
            planned[slot] += qty
            if slot < i:              # earlier arrival lifts the balances in between
                closing[slot:i] += qty
                opening[slot + 1:i + 1] += qty
            projected += qty
            orders.append({"arrival": slot + 1, "need_week": week, "required": required,
                           "qty": qty, "capped": capped})
        closing[i] = projected
        bal = projected
    return {"opening": opening, "planned": planned, "closing": closing, "orders": orders}


def find_runs(closing):
    """Unbroken runs of weeks with closing < 0 -> list of (start_week, end_week)."""
    runs, start = [], None
    for i, v in enumerate(closing):
        if v < -1e-9 and start is None:
            start = i + 1
        elif v >= -1e-9 and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(closing)))
    return runs


# =============================================================================
# loading
# =============================================================================
def load(data_dir: Path) -> dict:
    d = {t: read_table(data_dir, t) for t in [
        "sku", "location", "supplier", "sku_location", "supplier_sku", "supplier_capacity",
        "lead_time", "uom_conversion", "sku_substitute", "bom", "forecast_demand",
        "inventory", "purchase_order", "purchase_order_event", "production_plan"]}
    num = {"sku": ["case_size", "unit_cost"], "supplier_sku": ["moq", "unit_price"],
           "supplier_capacity": ["capacity_qty"], "lead_time": ["lead_time_weeks"],
           "uom_conversion": ["factor"], "sku_substitute": ["ratio"], "bom": ["qty_per"],
           "forecast_demand": ["qty", "confidence"], "inventory": ["on_hand_qty"],
           "purchase_order": ["qty"], "purchase_order_event": ["delay_weeks", "event_seq"],
           "production_plan": ["planned_qty", "capacity_qty"]}
    for t, cols in num.items():
        for c in cols:
            d[t][c] = pd.to_numeric(d[t][c])
    return d


class IssueLog:
    def __init__(self):
        self.rows = []

    def add(self, issue_type, entity, record_id, related, action):
        iid = f"ISS-{len(self.rows) + 1:06d}"
        self.rows.append({"issue_id": iid, "issue_type": issue_type, "entity": entity,
                          "record_id": record_id, "related_ids": related, "action_taken": action})
        return iid

    def df(self):
        cols = ["issue_id", "issue_type", "entity", "record_id", "related_ids", "action_taken"]
        return pd.DataFrame(self.rows, columns=cols)


# =============================================================================
# step 1: clean inbound supply
# =============================================================================
def clean_receipts(d, issues: IssueLog):
    conv = {(r.sku_id, r.from_uom): r.factor for r in d["uom_conversion"].itertuples()}
    lt = {(r.supplier_id, r.sku_id, r.location_id): (int(r.lead_time_weeks), r.lead_time_id)
          for r in d["lead_time"].itertuples()}
    case = dict(zip(d["sku"].sku_id, d["sku"].case_size))

    po = d["purchase_order"].copy()
    po["order_i"] = po.order_week.map(WI)
    po["promised_i"] = po.promised_arrival_week.map(WI)
    po["delay"] = po.expected_arrival_week.map(WI) - po.promised_i
    po = po[~po.status.isin(["CANCELLED", "RECEIVED"])].sort_values("po_id")
    po["adjustment"] = ""
    issue_of = defaultdict(list)       # po_id -> issue ids touching it

    # (a) the same supplier confirmation counted twice
    keep = []
    first_by_ref = {}
    for r in po.itertuples():
        if r.supplier_ref in first_by_ref:
            iid = issues.add("INBOUND_DOUBLE_COUNTED", "purchase_order", r.po_id,
                             first_by_ref[r.supplier_ref], "excluded duplicate of same supplier_ref")
            issue_of[first_by_ref[r.supplier_ref]].append(iid)
            continue
        first_by_ref[r.supplier_ref] = r.po_id
        keep.append(r.Index)
    po = po.loc[keep].copy()

    # (b) units of measure with no conversion
    po["factor"] = [conv.get((s, u)) for s, u in zip(po.sku_id, po.uom)]
    bad = po.factor.isna()
    for r in po[bad].itertuples():
        iid = issues.add("UOM_MISMATCH", "purchase_order", r.po_id, r.sku_id,
                         f"excluded: no conversion from {r.uom} for {r.sku_id}")
        issue_of[r.po_id].append(iid)
    excluded_uom = po[bad][["po_id", "sku_id", "location_id", "promised_i"]].copy()
    po = po[~bad].copy()
    po["qty_base"] = po.qty * po.factor

    # (c) arrival promised faster than the lead time allows
    fixed = []
    for r in po.itertuples():
        L, lt_id = lt[(r.supplier_id, r.sku_id, r.location_id)]
        earliest = r.order_i + L
        if r.promised_i < earliest:
            iid = issues.add("LEAD_TIME_IGNORED", "purchase_order", r.po_id, lt_id,
                             f"promised {WL(r.promised_i)} < order + {L}w lead time; moved to {WL(earliest)}")
            issue_of[r.po_id].append(iid)
            fixed.append(earliest)
            po.loc[r.Index, "adjustment"] = f"lead time fix {WL(r.promised_i)}->{WL(earliest)}"
        else:
            fixed.append(r.promised_i)
    po["promised_i"] = fixed

    # (d) supplier weekly capacity: overflow deferred to next week(s), split if needed
    cap = d["supplier_capacity"]
    capq = {(r.supplier_id, r.sku_id, WI(r.week)): r.capacity_qty for r in cap.itertuples()}
    capid = {(r.supplier_id, r.sku_id, WI(r.week)): r.capacity_id for r in cap.itertuples()}
    remaining = {}
    lines = []      # firm receipt lines
    deferred_info = {}   # po_id -> capacity_id that caused deferral
    for (sup, sku), g in po.groupby(["supplier_id", "sku_id"], sort=True):
        g = g.sort_values(["promised_i", "po_id"])
        queue = defaultdict(list)            # week -> [(po_row, qty_left, deferred_from_cap)]
        for r in g.itertuples():
            queue[r.promised_i].append([r, r.qty_base, None])
        weeks = sorted(queue)
        w = weeks[0] if weeks else 1
        while queue:
            if w not in queue:
                w = min(queue)
            items = queue.pop(w)
            key = (sup, sku, w)
            if w < 1 or w > H or key not in capq:      # outside capacity calendar: accept as is
                for r, q, src in items:
                    lines.append((r, w, q, src))
                w += 1
                continue
            room = remaining.get(key, capq[key])
            original = [it for it in items if it[2] is None]
            orig_load = sum(it[1] for it in original)
            if orig_load > capq[key] + 1e-9:
                iid = issues.add("SUPPLIER_CAPACITY_EXCEEDED", "supplier_capacity", capid[key],
                                 ";".join(it[0].po_id for it in original),
                                 f"firm POs {orig_load:.0f} > capacity {capq[key]:.0f}; overflow deferred")
                for it in original:
                    issue_of[it[0].po_id].append(iid)
            # carried-over (deferred) items first, then original by po_id
            items.sort(key=lambda it: (it[2] is None, it[0].po_id))
            for r, q, src in items:
                take = min(q, max(room, 0.0))
                if take > 1e-9:
                    lines.append((r, w, take, src))
                    room -= take
                if q - take > 1e-9:
                    queue[w + 1].append([r, q - take, src or capid[key]])
                    deferred_info[r.po_id] = src or capid[key]
            remaining[key] = room
            w += 1

    fr = []
    for r, w, q, src in lines:
        receipt = w + int(r.delay)
        note = [r.adjustment] if r.adjustment else []
        if src:
            note.append(f"deferred by capacity {src}")
        if r.delay:
            note.append(f"delayed {int(r.delay)}w")
        fr.append({"po_id": r.po_id, "sku_id": r.sku_id, "location_id": r.location_id,
                   "supplier_id": r.supplier_id, "promised_i": r.promised_i, "receipt_i": receipt,
                   "qty_base": float(q), "delay": int(r.delay), "deferred_by": src or "",
                   "adjustment": "; ".join(note)})
    fr = pd.DataFrame(fr)
    # merge split lines that land in the same week
    fr = (fr.groupby(["po_id", "receipt_i"], as_index=False)
            .agg({"sku_id": "first", "location_id": "first", "supplier_id": "first",
                  "promised_i": "min", "qty_base": "sum", "delay": "first",
                  "deferred_by": "first", "adjustment": "first"}))
    fr["receipt_week"] = fr.receipt_i.map(WL)
    return fr, remaining, capq, excluded_uom, issue_of, po


# =============================================================================
# step 2: demand, production, BOM explosion
# =============================================================================
def demand_and_production(d, issues: IssueLog):
    conv = {(r.sku_id, r.from_uom): r.factor for r in d["uom_conversion"].itertuples()}
    fc = d["forecast_demand"].copy()
    fc["factor"] = [conv.get((s, u)) for s, u in zip(fc.sku_id, fc.uom)]
    for r in fc[fc.factor.isna()].itertuples():
        issues.add("UOM_MISMATCH", "forecast_demand", r.demand_id, r.sku_id,
                   f"excluded from PAB: no conversion from {r.uom} for {r.sku_id}")
    fc["qty_base"] = (fc.qty * fc.factor).fillna(0.0)
    fc["week_i"] = fc.week.map(WI)

    pp = d["production_plan"].copy()
    pp["week_i"] = pp.week.map(WI)
    pp["produced"] = np.minimum(pp.planned_qty, pp.capacity_qty).astype(float)
    dep = pp.merge(d["bom"], left_on="sku_id", right_on="parent_sku_id")
    dep["qty_base"] = dep.produced * dep.qty_per
    dep = dep[["production_id", "component_sku_id", "location_id", "week", "week_i", "qty_base"]]
    return fc, pp, dep


# =============================================================================
# step 3: PAB for every SKU-location
# =============================================================================
def build_pab(d, fr, fc, pp, dep, remaining, capq):
    sku = d["sku"].set_index("sku_id")
    conv = {(r.sku_id, r.from_uom): r.factor for r in d["uom_conversion"].itertuples()}
    inv = {(r.sku_id, r.location_id): r.on_hand_qty * conv.get((r.sku_id, r.uom), 0.0)
           for r in d["inventory"].itertuples()}
    lt = {(r.supplier_id, r.sku_id, r.location_id): int(r.lead_time_weeks) for r in d["lead_time"].itertuples()}
    moq = {(r.supplier_id, r.sku_id): float(r.moq) for r in d["supplier_sku"].itertuples()}

    def arr(df, keys, wcol, vcol):
        out = defaultdict(lambda: np.zeros(H))
        df = df[(df[wcol] >= 1) & (df[wcol] <= H)]
        for k, w, v in zip(zip(*[df[c] for c in keys]), df[wcol], df[vcol]):
            out[k][w - 1] += v
        return out

    firm = arr(fr, ["sku_id", "location_id"], "receipt_i", "qty_base")
    indep = arr(fc, ["sku_id", "location_id"], "week_i", "qty_base")
    prod = arr(pp, ["sku_id", "location_id"], "week_i", "produced")
    depd = arr(dep, ["component_sku_id", "location_id"], "week_i", "qty_base")

    # capacity left for planned orders, per supplier-sku, indexed by arrival week
    cap_left = {}
    for (sup, s, w), q in capq.items():
        if 1 <= w <= H:
            cap_left.setdefault((sup, s), np.zeros(H))[w - 1] = remaining.get((sup, s, w), q)

    sl = d["sku_location"].copy()
    sl["crit"] = sl.sku_id.map(sku.criticality)
    sl = sl.sort_values(["crit", "sku_id", "location_id"])     # A-items claim capacity first

    rows, planned_orders, meta = [], [], {}
    pairs_out = {}
    for r in sl.itertuples():
        key = (r.sku_id, r.location_id)
        sup = r.primary_supplier_id or None
        if sup:
            L = lt[(sup, r.sku_id, r.location_id)]
            fence = 1 + L
            m = moq[(sup, r.sku_id)]
            capr = cap_left.setdefault((sup, r.sku_id), np.full(H, 1e18))
        else:                         # manufactured: supply comes from production only
            L, fence, m, capr = 0, H + 1, 0, None
        res = roll_pab(inv.get(key, 0.0), firm[key], prod[key], indep[key], depd[key],
                       fence, m, int(sku.loc[r.sku_id, "case_size"]), capr)
        meta[key] = {"supplier": sup, "lead": L, "fence": fence}
        pairs_out[key] = res
        for o in res["orders"]:
            planned_orders.append({"sku_id": r.sku_id, "location_id": r.location_id, "supplier_id": sup,
                                   "arrival_i": o["arrival"], "order_i": o["arrival"] - L,
                                   "required_qty": round(o["required"], 4), "qty": o["qty"],
                                   "capped_by_capacity": "Y" if o["capped"] else "N"})
        rows.append(pd.DataFrame({
            "sku_id": r.sku_id, "location_id": r.location_id, "week_i": np.arange(1, H + 1),
            "in_firm_zone": np.where(np.arange(1, H + 1) < fence, "Y", "N"),
            "opening": res["opening"], "firm_receipts": firm[key], "production_receipts": prod[key],
            "planned_receipts": res["planned"], "independent_demand": indep[key],
            "dependent_demand": depd[key], "closing": res["closing"]}))
    pab = pd.concat(rows, ignore_index=True)
    pab["week"] = pab.week_i.map(WL)
    po_df = pd.DataFrame(planned_orders)
    if len(po_df):
        po_df = po_df.sort_values(["sku_id", "location_id", "arrival_i"]).reset_index(drop=True)
        po_df["planned_order_id"] = [f"PLN-2026-{i + 1:06d}" for i in range(len(po_df))]
        po_df["order_week"] = po_df.order_i.map(WL)
        po_df["arrival_week"] = po_df.arrival_i.map(WL)
    return pab, po_df, pairs_out, meta


# =============================================================================
# step 4: shortages + causes + priority
# =============================================================================
def detect_shortages(d, pab_pairs, meta, fc, fr, pp, plo, issue_of, excluded_uom, issues):
    sku = d["sku"].set_index("sku_id")
    lt_id = {(r.supplier_id, r.sku_id, r.location_id): r.lead_time_id for r in d["lead_time"].itertuples()}
    inv_id = {(r.sku_id, r.location_id): r.inventory_id for r in d["inventory"].itertuples()}
    fc_by = {k: g.sort_values("week_i") for k, g in fc.groupby(["sku_id", "location_id"])}
    fr_by = {k: g for k, g in fr.groupby(["sku_id", "location_id"])}
    pp_by = {k: g for k, g in pp.groupby(["sku_id", "location_id"])}
    plo_by = {k: g for k, g in plo.groupby(["sku_id", "location_id"])} if len(plo) else {}
    uom_by = {k: g for k, g in excluded_uom.groupby(["sku_id", "location_id"])}
    ev = d["purchase_order_event"]
    delay_ev = dict(zip(ev.po_id[ev.event_type == "DELAYED"], ev.event_id[ev.event_type == "DELAYED"]))

    shortages, causes = [], []
    for key in sorted(pab_pairs):
        res = pab_pairs[key]
        for start, end in find_runs(res["closing"]):
            s_id, loc = key
            peak = float(-res["closing"][start - 1:end].min())
            m = meta[key]
            sid = f"SHORT-2026-{len(shortages) + 1:06d}"
            shortages.append({
                "shortage_id": sid, "sku_id": s_id, "location_id": loc,
                "demand_id": f"DEM-{s_id}-{loc}-{WL(start)}", "start_i": start, "end_i": end,
                "start_week": WL(start), "end_week": WL(end), "duration_weeks": end - start + 1,
                "peak_deficit": round(peak, 4),
                "shortfall_value": round(peak * float(sku.loc[s_id, "unit_cost"]), 2),
                "in_firm_zone": "Y" if start < m["fence"] and m["supplier"] else "N",
                "status": "OPEN"})
            cs = []

            def cause(code, ent, eid, detail):
                cs.append({"shortage_id": sid, "cause_code": code, "evidence_entity": ent,
                           "evidence_id": eid, "detail": detail})

            if m["supplier"] and start < m["fence"]:
                cause("INSIDE_LEAD_TIME", "lead_time", lt_id[(m["supplier"], s_id, loc)],
                      f"starts {WL(start)}, before earliest new arrival {WL(m['fence'])}")
            g = fc_by.get(key)
            if g is not None:
                q = g.qty_base.values
                for w in range(start, end + 1):
                    hist = q[max(0, w - 1 - C.SPIKE_LOOKBACK):w - 1]
                    ref = hist.mean() if len(hist) else q.mean()
                    if ref > 0 and q[w - 1] > C.SPIKE_FACTOR * ref:
                        cause("DEMAND_SPIKE", "forecast_demand", g.demand_id.values[w - 1],
                              f"{q[w - 1]:.0f} vs trailing avg {ref:.0f}")
                conf = g.confidence.values[start - 1:end].mean()
                if conf < C.LOW_CONFIDENCE:
                    cause("FORECAST_UNCERTAIN", "forecast_demand", g.demand_id.values[start - 1],
                          f"avg confidence {conf:.2f} in shortage window")
            f = fr_by.get(key)
            if f is not None:
                for r in f.itertuples():
                    if r.delay > 0 and r.promised_i <= end and r.receipt_i > start:
                        cause("SUPPLY_DELAY", "purchase_order_event", delay_ev.get(r.po_id, r.po_id),
                              f"{r.po_id} promised {WL(r.promised_i)}, arrives {r.receipt_week}")
                    if r.deferred_by and r.promised_i <= end:
                        cause("SUPPLIER_CONSTRAINED", "supplier_capacity", r.deferred_by,
                              f"{r.po_id} deferred to {r.receipt_week} by supplier capacity")
            p = plo_by.get(key)
            if p is not None:
                for r in p[(p.capped_by_capacity == "Y") & (p.arrival_i >= start) & (p.arrival_i <= end)].itertuples():
                    cause("SUPPLIER_CONSTRAINED", "planned_order", r.planned_order_id,
                          f"needed {r.required_qty:.0f}, capacity allowed {r.qty:.0f}")
            pg = pp_by.get(key)
            if pg is not None:
                for r in pg[(pg.week_i >= start - 2) & (pg.week_i <= end) & (pg.planned_qty > pg.capacity_qty)].itertuples():
                    cause("PRODUCTION_CONSTRAINED", "production_plan", r.production_id,
                          f"planned {r.planned_qty} > capacity {r.capacity_qty}")
            u = uom_by.get(key)
            if u is not None:
                for r in u[u.promised_i <= end].itertuples():
                    for iid in issue_of.get(r.po_id, []):
                        cause("DATA_ISSUE", "issue_log", iid, f"{r.po_id} excluded (unit mismatch)")
            if f is not None:
                for r in f[(f.promised_i <= end + 3)].itertuples():
                    for iid in issue_of.get(r.po_id, []):
                        cause("DATA_ISSUE", "issue_log", iid, f"{r.po_id} adjusted by data check")
            if not cs:
                cause("LOW_COVERAGE", "inventory", inv_id[key],
                      "on-hand plus scheduled supply below cumulative demand")
            seen = set()
            for c_ in cs:
                k2 = (c_["cause_code"], c_["evidence_id"])
                if k2 not in seen:
                    seen.add(k2)
                    causes.append(c_)
    sh = pd.DataFrame(shortages)
    if len(sh):
        w = sh.sku_id.map(sku.criticality).map(C.CRITICALITY_WEIGHT)
        sh["priority_score"] = (w * sh.shortfall_value / sh.start_i).round(4)
        order = sh.sort_values(["priority_score", "shortage_id"], ascending=[False, True]).shortage_id
        sh["priority_rank"] = sh.shortage_id.map({s: i + 1 for i, s in enumerate(order)})
    return sh, pd.DataFrame(causes)


# =============================================================================
# step 5: mitigations
# =============================================================================
def mitigations(d, sh, pab_pairs, meta, fr, pp, capq, remaining_after, issues):
    sku = d["sku"].set_index("sku_id")
    lt = {(r.supplier_id, r.sku_id, r.location_id): int(r.lead_time_weeks) for r in d["lead_time"].itertuples()}
    ss = d["supplier_sku"]
    alts = {k: g for k, g in ss[ss.is_primary == "N"].groupby("sku_id")}
    subs = {k: g for k, g in d["sku_substitute"].groupby("sku_id")}
    locs_of = d["sku_location"].groupby("sku_id").location_id.apply(list).to_dict()
    fr_by = {k: g for k, g in fr.groupby(["sku_id", "location_id"])}
    pp_by = {k: g.sort_values("week_i") for k, g in pp.groupby(["sku_id", "location_id"])}
    bom = {k: g for k, g in d["bom"].groupby("parent_sku_id")}
    blocked_logged = set()

    out = []
    for s in sh.itertuples():
        key = (s.sku_id, s.location_id)
        start, end, peak = s.start_i, s.end_i, s.peak_deficit
        cost = float(sku.loc[s.sku_id, "unit_cost"])
        case = int(sku.loc[s.sku_id, "case_size"])
        opts = []

        def opt(mtype, ref, qty, arrival, total, covered, weeks, feasible, reason=""):
            covered = min(covered, peak) if feasible == "Y" else 0.0
            opts.append({"mitigation_type": mtype, "source_ref": ref, "qty": round(qty, 4),
                         "arrival_week": WL(arrival) if arrival else "",
                         "total_cost": round(total, 2), "units_covered": round(covered, 4),
                         "fill_rate": round(covered / peak, 4) if peak else 0.0,
                         "cost_per_unit_covered": round(total / covered, 4) if covered > 0 else None,
                         "weeks_recovered": int(max(weeks, 0)) if feasible == "Y" else 0,
                         "feasible": feasible, "rejection_reason": reason})

        # 1. expedite an open PO that lands after the shortage starts
        f = fr_by.get(key)
        if f is not None:
            late = f[(f.receipt_i > start) & (f.receipt_i <= end + C.EXPEDITE_MAX_WEEKS)].sort_values("receipt_i")
            if len(late):
                r = late.iloc[0]
                new = max(int(r.receipt_i) - C.EXPEDITE_MAX_WEEKS, start, C.AS_OF_WEEK + 1)
                feas = new <= end and new < r.receipt_i
                opt("EXPEDITE_PO", r.po_id, r.qty_base, new, r.qty_base * cost * C.EXPEDITE_COST_PCT,
                    r.qty_base, min(r.receipt_i, end + 1) - new, "Y" if feas else "N",
                    "" if feas else "cannot pull in before shortage ends")
        # 2. alternate supplier ordered today
        for a in (alts.get(s.sku_id, pd.DataFrame()).itertuples()):
            L = lt.get((a.supplier_id, s.sku_id, s.location_id))
            if L is None:
                continue
            arrival = C.AS_OF_WEEK + L
            qty = float(np.ceil(max(peak, a.moq) / case) * case)
            room = remaining_after.get((a.supplier_id, s.sku_id, arrival),
                                       capq.get((a.supplier_id, s.sku_id, arrival), 0.0))
            if arrival > end:
                opt("ALT_SUPPLIER", a.supplier_id, qty, arrival, qty * a.unit_price, 0, 0, "N",
                    f"lead time {L}w: arrives {WL(arrival)}, after shortage ends")
            elif room < qty:
                opt("ALT_SUPPLIER", a.supplier_id, qty, arrival, qty * a.unit_price, 0, 0, "N",
                    f"insufficient capacity ({room:.0f} < {qty:.0f}) in {WL(arrival)}")
            else:
                opt("ALT_SUPPLIER", a.supplier_id, qty, arrival, qty * a.unit_price, peak,
                    end - max(arrival, start) + 1, "Y")
        # 3. transfer from another location that stays >= 0 afterwards
        best = None
        ship = max(C.AS_OF_WEEK, start - C.TRANSFER_TRANSIT_WEEKS)
        arrival = ship + C.TRANSFER_TRANSIT_WEEKS
        for loc in locs_of.get(s.sku_id, []):
            if loc == s.location_id:
                continue
            donor = pab_pairs[(s.sku_id, loc)]["closing"]
            avail = float(donor[ship - 1:].min())
            if avail > 0 and (best is None or avail > best[1]):
                best = (loc, avail)
        if best:
            qty = min(peak, best[1])
            feas = arrival <= end
            opt("TRANSFER", best[0], qty, arrival, qty * cost * C.TRANSFER_COST_PCT, qty,
                end - max(arrival, start) + 1, "Y" if feas else "N",
                "" if feas else "transit too long")
        elif len(locs_of.get(s.sku_id, [])) > 1:
            opt("TRANSFER", "", 0, None, 0, 0, 0, "N", "no other location keeps PAB >= 0 after transfer")
        # 4. substitute SKU at the same location (approved only)
        for sb in subs.get(s.sku_id, pd.DataFrame()).itertuples():
            ref = f"{s.sku_id}>{sb.substitute_sku_id}"
            if sb.approved != "Y":
                opt("SUBSTITUTE", sb.substitute_sku_id, 0, None, 0, 0, 0, "N", "UNAPPROVED_SUBSTITUTE")
                continue
            other = pab_pairs.get((sb.substitute_sku_id, s.location_id))
            if other is None:
                opt("SUBSTITUTE", sb.substitute_sku_id, 0, None, 0, 0, 0, "N", "substitute not stocked here")
                continue
            avail = float(other["closing"][start - 1:].min())
            need = peak * sb.ratio
            q = min(need, max(avail, 0.0))
            covered = q / sb.ratio
            sub_cost = float(sku.loc[sb.substitute_sku_id, "unit_cost"])
            delta = max(0.0, sub_cost * sb.ratio - cost) * covered
            opt("SUBSTITUTE", sb.substitute_sku_id, q, start, delta, covered, s.duration_weeks if covered else 0,
                "Y" if covered > 0 else "N", "" if covered > 0 else "substitute has no surplus")
        # 5. extra production using spare plant capacity
        pg = pp_by.get(key)
        if pg is not None:
            win = pg[(pg.week_i >= C.AS_OF_WEEK) & (pg.week_i <= end)]
            spare = float((win.capacity_qty - win.planned_qty).clip(lower=0).sum())
            extra = min(peak, spare)
            comp_ok = True
            for c in bom.get(s.sku_id, pd.DataFrame()).itertuples():
                cl = pab_pairs[(c.component_sku_id, s.location_id)]["closing"][:end]
                if cl.min() < extra * c.qty_per:
                    comp_ok = False
            if extra > 0 and comp_ok:
                opt("INCREASE_PRODUCTION", s.location_id, extra, start, extra * cost, extra,
                    s.duration_weeks, "Y")
            else:
                opt("INCREASE_PRODUCTION", s.location_id, extra, None, 0, 0, 0, "N",
                    "no spare plant capacity" if extra <= 0 else "BOM component short")
        # 6. do nothing: the cost of the backorder itself
        opt("ACCEPT_BACKORDER", "", 0, None, peak * cost * C.BACKORDER_PENALTY_PCT, 0, 0, "Y")
        opts[-1]["fill_rate"] = 0.0

        feas = [o for o in opts if o["feasible"] == "Y" and o["units_covered"] > 0]
        rec = min(feas, key=lambda o: (-o["fill_rate"], o["cost_per_unit_covered"])) if feas else opts[-1]
        for i, o in enumerate(opts):
            o.update({"mitigation_id": f"MIT-{s.shortage_id}-{i + 1:02d}", "shortage_id": s.shortage_id,
                      "recommended": "Y" if o is rec else "N"})
            out.append(o)
    return pd.DataFrame(out)


def log_unapproved_substitutes(d, issues):
    sub = d["sku_substitute"]
    for r in sub[sub.approved != "Y"].itertuples():
        issues.add("SUBSTITUTE_NOT_APPROVED", "sku_substitute", f"{r.sku_id}>{r.substitute_sku_id}",
                   r.sku_id, "blocked: never offered as a mitigation")


# =============================================================================
# orchestration
# =============================================================================
def run(data_dir: Path, compress: bool | None = None) -> dict:
    data_dir = Path(data_dir)
    compress = ("full" in data_dir.name) if compress is None else compress
    d = load(data_dir / "input")
    issues = IssueLog()
    log_unapproved_substitutes(d, issues)
    fr, remaining, capq, excluded_uom, issue_of, _ = clean_receipts(d, issues)
    fc, pp, dep = demand_and_production(d, issues)
    pab, plo, pairs, meta = build_pab(d, fr, fc, pp, dep, remaining, capq)
    # capacity left after planned orders, for mitigation feasibility
    rem_after = dict(remaining)
    if len(plo):
        for (sup, s, w), q in plo.groupby(["supplier_id", "sku_id", "arrival_i"]).qty.sum().items():
            rem_after[(sup, s, w)] = rem_after.get((sup, s, w), capq.get((sup, s, w), 0.0)) - q
    sh, causes = detect_shortages(d, pairs, meta, fc, fr, pp, plo, issue_of, excluded_uom, issues)
    mit = mitigations(d, sh, pairs, meta, fr, pp, capq, rem_after, issues) if len(sh) else pd.DataFrame()

    out = data_dir / "output"
    write_table(issues.df(), out, "issue_log", compress)
    write_table(fr, out, "firm_receipt", compress)
    write_table(dep, out, "dependent_demand", compress)
    write_table(plo, out, "planned_order", compress)
    write_table(pab, out, "pab", compress)
    write_table(sh, out, "shortage", compress)
    write_table(causes, out, "shortage_cause", compress)
    write_table(mit, out, "mitigation_option", compress)

    summary = {
        "pairs_planned": len(pairs), "pab_rows": len(pab), "planned_orders": len(plo),
        "planned_orders_capped": int((plo.capped_by_capacity == "Y").sum()) if len(plo) else 0,
        "shortages": len(sh),
        "shortages_in_firm_zone": int((sh.in_firm_zone == "Y").sum()) if len(sh) else 0,
        "shortage_causes": causes.cause_code.value_counts().sort_index().to_dict() if len(causes) else {},
        "mitigation_options": len(mit),
        "recommended_by_type": (mit[mit.recommended == "Y"].mitigation_type.value_counts().sort_index().to_dict()
                                if len(mit) else {}),
        "issues_detected": issues.df().issue_type.value_counts().sort_index().to_dict(),
    }
    (data_dir / "reports").mkdir(exist_ok=True)
    (data_dir / "reports" / "plan_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    a = ap.parse_args()
    print(json.dumps(run(a.data), indent=2))


if __name__ == "__main__":
    main()
