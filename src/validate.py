"""Validation suite: integrity, lifecycle, reconciliation and policy checks.

Every check counts the rows that break a rule. 0 = pass. For the five
deliberate anomaly types, raw-data violations are allowed only if every one of
them is labelled in ground_truth (the validator may read ground truth; the
planning engine may not).

Usage:
  python -m src.validate --data data/starter
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from .config import week_index as WI
from .schema import TABLES, columns
from .tableio import read_table

TOL = 1e-3
ALLOWED = {("", "PLACED"), ("PLACED", "CONFIRMED"), ("PLACED", "CANCELLED"),
           ("CONFIRMED", "SHIPPED"), ("CONFIRMED", "CANCELLED"), ("SHIPPED", "RECEIVED"),
           ("PLACED", "PLACED"), ("CONFIRMED", "CONFIRMED"), ("SHIPPED", "SHIPPED")}


class Report:
    def __init__(self):
        self.checks = []

    def add(self, category, name, bad, sample=None, note=""):
        bad = int(bad)
        self.checks.append({"category": category, "check": name, "status": "PASS" if bad == 0 else "FAIL",
                            "violations": bad, "note": note,
                            "sample": [str(s) for s in (list(sample)[:5] if sample is not None else [])]})

    def anomaly(self, name, found: set, labelled: set):
        unexplained = found - labelled
        missing = labelled - found
        self.checks.append({"category": "labelled_anomalies", "check": name,
                            "status": "PASS" if not unexplained and not missing else "FAIL",
                            "violations": len(unexplained) + len(missing),
                            "note": f"{len(found)} found in raw data, {len(labelled)} labelled; "
                                    f"{len(unexplained)} unlabelled, {len(missing)} labelled but absent",
                            "sample": sorted(unexplained | missing)[:5]})


def load_all(root: Path):
    d = {}
    for t in TABLES:
        sub = "output" if TABLES[t]["kind"] == "output" else "input"
        d[t] = read_table(root / sub, t)
    d["ground_truth"] = read_table(root / "ground_truth", "ground_truth")
    return d


def num(s):
    return pd.to_numeric(s, errors="coerce")


# -----------------------------------------------------------------------------
def check_schema(d, rep):
    for t, spec in TABLES.items():
        df = d[t]
        rep.add("schema", f"{t}: columns match data dictionary", int(list(df.columns) != columns(t)))
        pk = spec["pk"]
        dup = df.duplicated(pk, keep=False)
        rep.add("primary_keys", f"{t}: PK {'+'.join(pk)} unique", dup.sum(), df.loc[dup, pk[0]])
        rep.add("duplicates", f"{t}: no fully duplicated rows", df.duplicated().sum())
        for u in spec.get("unique", []):
            dup = df.duplicated(u, keep=False)
            rep.add("primary_keys", f"{t}: unique {'+'.join(u)}", dup.sum(), df.loc[dup, u[0]])
        for name, typ, req, allowed, unit, uniq, rule in spec["fields"]:
            col = df[name]
            empty = col == ""
            if req:
                rep.add("required", f"{t}.{name} not empty", empty.sum())
            vals = col[~empty]
            if uniq and name not in pk:
                rep.add("primary_keys", f"{t}.{name} unique", vals.duplicated().sum())
            if isinstance(allowed, str):
                bad = ~vals.str.match(allowed)
                rep.add("formats", f"{t}.{name} matches {allowed}", bad.sum(), vals[bad])
            elif isinstance(allowed, tuple) and allowed and isinstance(allowed[0], str):
                bad = ~vals.isin(allowed)
                rep.add("enums", f"{t}.{name} in allowed values", bad.sum(), vals[bad])
            elif isinstance(allowed, tuple) and len(allowed) == 2:
                v = num(vals)
                bad = v.isna() | (v < allowed[0] - TOL) | (v > allowed[1] + TOL)
                rep.add("ranges", f"{t}.{name} in [{allowed[0]}, {allowed[1]}]", bad.sum(), vals[bad])
            if typ == "int" and len(vals):
                v = num(vals)
                rep.add("types", f"{t}.{name} is integer", ((v - v.round()).abs() > 1e-9).sum())


def check_fks(d, rep):
    for t, spec in TABLES.items():
        df = d[t]
        for cols, target in spec["fks"].items():
            cols = list(cols) if isinstance(cols, tuple) else [cols]
            if "." in target:
                pt, pc = target.split(".")
                pcols = [pc]
            else:
                pt, pcols = target, TABLES[target]["pk"]
            sub = df[cols]
            sub = sub[(sub != "").all(axis=1)]
            parent = set(map(tuple, d[pt][pcols].values))
            bad = [tuple(r) for r in sub.values if tuple(r) not in parent]
            rep.add("foreign_keys", f"{t}.{'+'.join(cols)} -> {pt}.{'+'.join(pcols)}", len(bad), bad)


def check_ids_and_dates(d, rep):
    fc = d["forecast_demand"]
    exp = "DEM-" + fc.sku_id + "-" + fc.location_id + "-" + fc.week
    rep.add("formats", "demand_id = DEM-<sku>-<location>-<week>", (exp != fc.demand_id).sum())
    m = d["mitigation_option"]
    rep.add("formats", "mitigation_id = MIT-<shortage_id>-NN",
            (~m.apply(lambda r: r.mitigation_id.startswith(f"MIT-{r.shortage_id}-"), axis=1)).sum() if len(m) else 0)
    po = d["purchase_order"]
    o, p, e = po.order_week.map(WI), po.promised_arrival_week.map(WI), po.expected_arrival_week.map(WI)
    rep.add("dates", "PO order_week <= as-of week", (o > C.AS_OF_WEEK).sum())
    rep.add("dates", "PO order_week < promised_arrival_week", (o >= p).sum())
    rep.add("dates", "PO promised <= expected arrival", (p > e).sum())
    for t in ("supplier_sku", "lead_time"):
        x = d[t]
        rep.add("dates", f"{t} effective_from <= effective_to",
                (x.effective_from.map(WI) > x.effective_to.map(WI)).sum())
    sh = d["shortage"]
    rep.add("dates", "shortage start_week <= end_week", (sh.start_week.map(WI) > sh.end_week.map(WI)).sum())
    rep.add("dates", "shortage duration = end - start + 1",
            (sh.end_week.map(WI) - sh.start_week.map(WI) + 1 != num(sh.duration_weeks)).sum())
    pl = d["planned_order"]
    rep.add("dates", "planned order placed no earlier than as-of week", (pl.order_week.map(WI) < C.AS_OF_WEEK).sum())
    inv = d["inventory"]
    rep.add("dates", "inventory snapshot is the as-of week", (inv.as_of_week.map(WI) != C.AS_OF_WEEK).sum())


def check_lifecycle(d, rep):
    ev = d["purchase_order_event"].copy()
    ev["seq"] = num(ev.event_seq)
    ev["wk"] = ev.event_week.map(WI)
    ev = ev.sort_values(["po_id", "seq"])
    g = ev.groupby("po_id")
    gaps = g.seq.apply(lambda s: list(s) != list(range(1, len(s) + 1)))
    rep.add("lifecycle", "event_seq is 1..n per PO, no gaps", gaps.sum(), gaps[gaps].index)
    rep.add("lifecycle", "first event is PLACED", (g.event_type.first() != "PLACED").sum())
    prev = g.to_status.shift().fillna("")
    trans = list(zip(ev.from_status, ev.to_status))
    bad = [t for t in trans if t not in ALLOWED]
    rep.add("lifecycle", "every transition is allowed", len(bad), bad)
    rep.add("lifecycle", "from_status = previous to_status", (ev.from_status != prev).sum())
    rep.add("lifecycle", "event weeks non-decreasing", (g.wk.diff().fillna(0) < 0).sum())
    rep.add("lifecycle", "no event after as-of week", (ev.wk > C.AS_OF_WEEK).sum())
    rep.add("lifecycle", "delay_weeks > 0 only on DELAYED",
            ((num(ev.delay_weeks) > 0) != (ev.event_type == "DELAYED")).sum())
    po = d["purchase_order"].set_index("po_id")
    rep.add("reconciliation", "PO.status = last event to_status",
            (po.status != g.to_status.last().reindex(po.index)).sum())
    delay = g.delay_weeks.apply(lambda s: num(s).sum()).reindex(po.index).fillna(0)
    rep.add("reconciliation", "PO.expected_arrival = promised + sum(event delays)",
            (po.expected_arrival_week.map(WI) != po.promised_arrival_week.map(WI) + delay).sum())
    rep.add("lifecycle", "every PO has events", (~po.index.isin(ev.po_id)).sum())


def check_pab(d, rep):
    pab = d["pab"].copy()
    for c in ["opening", "firm_receipts", "production_receipts", "planned_receipts",
              "independent_demand", "dependent_demand", "closing"]:
        pab[c] = num(pab[c])
    pab["wk"] = pab.week.map(WI)
    pab = pab.sort_values(["sku_id", "location_id", "wk"])
    calc = (pab.opening + pab.firm_receipts + pab.production_receipts + pab.planned_receipts
            - pab.independent_demand - pab.dependent_demand)
    rep.add("reconciliation", "PAB: closing = opening + receipts + production + planned - demand",
            ((calc - pab.closing).abs() > TOL).sum())
    prev = pab.groupby(["sku_id", "location_id"]).closing.shift()
    chain = pab.wk > 1
    rep.add("reconciliation", "PAB: opening = previous week closing",
            ((pab.opening[chain] - prev[chain]).abs() > TOL).sum())
    rep.add("reconciliation", "PAB: 52 weeks per SKU-location",
            (pab.groupby(["sku_id", "location_id"]).size() != C.HORIZON_WEEKS).sum())
    sl = set(map(tuple, d["sku_location"][["sku_id", "location_id"]].values))
    rep.add("reconciliation", "PAB covers every SKU-location",
            len(sl - set(map(tuple, pab[["sku_id", "location_id"]].drop_duplicates().values))))

    conv = {(r.sku_id, r.from_uom): float(r.factor) for r in d["uom_conversion"].itertuples()}
    key = ["sku_id", "location_id", "wk"]
    p = pab.set_index(key)

    inv = d["inventory"]
    ib = pd.Series([num(pd.Series([q])).iloc[0] * conv.get((s, u), 0) for s, u, q in
                    zip(inv.sku_id, inv.uom, inv.on_hand_qty)],
                   index=pd.MultiIndex.from_arrays([inv.sku_id, inv.location_id, [1] * len(inv)]))
    w1 = p.opening.reindex(ib.index)
    rep.add("reconciliation", "PAB week 1 opening = inventory on-hand (base units)", ((w1 - ib).abs() > TOL).sum())

    fc = d["forecast_demand"]
    f = num(fc.qty) * pd.Series([conv.get((s, u), 0.0) for s, u in zip(fc.sku_id, fc.uom)])
    fb = pd.Series(f.values, index=pd.MultiIndex.from_arrays([fc.sku_id, fc.location_id, fc.week.map(WI)]))
    rep.add("reconciliation", "PAB independent_demand = forecast (converted; unit-mismatch rows = 0)",
            ((p.independent_demand.reindex(fb.index) - fb).abs() > TOL).sum())

    def summed(df, wcol, vcol, kcols=("sku_id", "location_id")):
        x = df.copy()
        x["wk"] = x[wcol].map(WI)
        x = x[(x.wk >= 1) & (x.wk <= C.HORIZON_WEEKS)]
        x[vcol] = num(x[vcol])
        return x.groupby(list(kcols) + ["wk"])[vcol].sum()

    for col, df, w, v, k in [("firm_receipts", d["firm_receipt"], "receipt_week", "qty_base", ("sku_id", "location_id")),
                             ("planned_receipts", d["planned_order"], "arrival_week", "qty", ("sku_id", "location_id")),
                             ("dependent_demand", d["dependent_demand"], "week", "qty_base",
                              ("component_sku_id", "location_id"))]:
        s = summed(df, w, v, k)
        s.index.names = key
        lhs = p[col]
        rhs = s.reindex(lhs.index).fillna(0)
        rep.add("reconciliation", f"PAB {col} = sum of {df is d['firm_receipt'] and 'firm_receipt' or col} rows",
                ((lhs - rhs).abs() > TOL).sum())
    pp = d["production_plan"]
    prod = np.minimum(num(pp.planned_qty), num(pp.capacity_qty))
    ps = pd.Series(prod.values, index=pd.MultiIndex.from_arrays([pp.sku_id, pp.location_id, pp.week.map(WI)]))
    rep.add("reconciliation", "PAB production_receipts = min(planned, capacity)",
            ((p.production_receipts.reindex(ps.index) - ps).abs() > TOL).sum())
    return pab


def check_shortages(d, rep, pab):
    sh = d["shortage"].copy()
    cl = pab.set_index(["sku_id", "location_id", "wk"]).closing
    bad_run, bad_peak = [], []
    for r in sh.itertuples():
        s, e = WI(r.start_week), WI(r.end_week)
        run = cl.loc[(r.sku_id, r.location_id)].loc[s:e]
        before = cl.get((r.sku_id, r.location_id, s - 1), 0)
        after = cl.get((r.sku_id, r.location_id, e + 1), 0)
        if (run >= -TOL).any() or before < -TOL or after < -TOL:
            bad_run.append(r.shortage_id)
        if abs(-run.min() - float(r.peak_deficit)) > TOL:
            bad_peak.append(r.shortage_id)
    rep.add("shortages", "shortage = maximal run of negative closing weeks", len(bad_run), bad_run)
    rep.add("reconciliation", "peak_deficit = -min(closing) in run", len(bad_peak), bad_peak)
    neg = pab[pab.closing < -TOL]
    covered = set()
    for r in sh.itertuples():
        for w in range(WI(r.start_week), WI(r.end_week) + 1):
            covered.add((r.sku_id, r.location_id, w))
    missed = [k for k in map(tuple, neg[["sku_id", "location_id", "wk"]].values) if k not in covered]
    rep.add("shortages", "every negative PAB week belongs to a shortage", len(missed), missed)
    sku = d["sku"].set_index("sku_id")
    val = num(sh.peak_deficit) * num(sh.sku_id.map(sku.unit_cost))
    rep.add("reconciliation", "shortfall_value = peak_deficit x unit_cost", ((val - num(sh.shortfall_value)).abs() > 0.01).sum())
    w = sh.sku_id.map(sku.criticality).map(C.CRITICALITY_WEIGHT)
    pr = w * num(sh.shortfall_value) / sh.start_week.map(WI)
    rep.add("reconciliation", "priority_score = weight x value / start week", ((pr - num(sh.priority_score)).abs() > 0.01).sum())
    rk = num(sh.priority_rank)
    rep.add("shortages", "priority ranks are 1..n", int(sorted(rk) != list(range(1, len(sh) + 1))))

    ca = d["shortage_cause"]
    rep.add("shortages", "every shortage has >= 1 explainable cause", (~sh.shortage_id.isin(ca.shortage_id)).sum())
    ev_ids = {"lead_time": "lead_time_id", "forecast_demand": "demand_id", "purchase_order_event": "event_id",
              "supplier_capacity": "capacity_id", "planned_order": "planned_order_id",
              "production_plan": "production_id", "issue_log": "issue_id", "inventory": "inventory_id"}
    bad = []
    for ent, g in ca.groupby("evidence_entity"):
        ids = set(d[ent][ev_ids[ent]])
        bad += [x for x in g.evidence_id if x not in ids]
    rep.add("foreign_keys", "every cause's evidence_id exists in its evidence table", len(bad), bad)


def check_mitigations(d, rep, pab):
    m = d["mitigation_option"].copy()
    sh = d["shortage"].set_index("shortage_id")
    for c in ["qty", "total_cost", "units_covered", "fill_rate"]:
        m[c] = num(m[c])
    peak = num(m.shortage_id.map(sh.peak_deficit))
    rep.add("mitigations", "units_covered <= peak_deficit", (m.units_covered > peak + TOL).sum())
    rep.add("mitigations", "fill_rate = units_covered / peak_deficit",
            ((m.fill_rate - (m.units_covered / peak).round(4)).abs() > 1e-3).sum())
    rec = m[m.recommended == "Y"].groupby("shortage_id").size()
    rep.add("mitigations", "exactly one recommended option per shortage",
            (rec.reindex(sh.index).fillna(0) != 1).sum())
    rep.add("mitigations", "recommended option is feasible", ((m.recommended == "Y") & (m.feasible != "Y")).sum())
    rep.add("mitigations", "infeasible options carry a rejection_reason",
            ((m.feasible == "N") & (m.rejection_reason == "")).sum())
    rep.add("mitigations", "every shortage has >= 2 options (incl. backorder baseline)",
            (m.groupby("shortage_id").size().reindex(sh.index).fillna(0) < 2).sum())

    # policy: substitutes must be approved
    subs = d["sku_substitute"]
    appr = set(map(tuple, subs[subs.approved == "Y"][["sku_id", "substitute_sku_id"]].values))
    s = m[(m.mitigation_type == "SUBSTITUTE") & (m.feasible == "Y")]
    bad = [r.mitigation_id for r in s.itertuples() if (sh.loc[r.shortage_id, "sku_id"], r.source_ref) not in appr]
    rep.add("mitigations", "feasible SUBSTITUTE only with approved = Y", len(bad), bad)
    # policy: alt supplier respects MOQ, lead time, capacity, shortage window
    ss = d["supplier_sku"].set_index(["supplier_id", "sku_id"])
    lt = d["lead_time"].set_index(["supplier_id", "sku_id", "location_id"])
    cap = d["supplier_capacity"].set_index(["supplier_id", "sku_id", "week"])
    a = m[(m.mitigation_type == "ALT_SUPPLIER") & (m.feasible == "Y")]
    bad = []
    for r in a.itertuples():
        s_ = sh.loc[r.shortage_id]
        moq = float(ss.loc[(r.source_ref, s_.sku_id), "moq"])
        L = int(lt.loc[(r.source_ref, s_.sku_id, s_.location_id), "lead_time_weeks"])
        c = float(cap.loc[(r.source_ref, s_.sku_id, r.arrival_week), "capacity_qty"])
        if r.qty < moq or WI(r.arrival_week) != C.AS_OF_WEEK + L or WI(r.arrival_week) > WI(s_.end_week) or r.qty > c:
            bad.append(r.mitigation_id)
    rep.add("mitigations", "feasible ALT_SUPPLIER respects MOQ, lead time, capacity, window", len(bad), bad)
    # policy: transfer leaves donor PAB >= 0
    cl = pab.set_index(["sku_id", "location_id", "wk"]).closing
    t = m[(m.mitigation_type == "TRANSFER") & (m.feasible == "Y")]
    bad = []
    for r in t.itertuples():
        s_ = sh.loc[r.shortage_id]
        ship = WI(r.arrival_week) - C.TRANSFER_TRANSIT_WEEKS
        donor = cl.loc[(s_.sku_id, r.source_ref)].loc[ship:]
        if donor.min() - r.qty < -TOL:
            bad.append(r.mitigation_id)
    rep.add("mitigations", "feasible TRANSFER keeps donor PAB >= 0", len(bad), bad)

    # planned orders: MOQ and capacity
    pl = d["planned_order"].copy()
    pl["qty"] = num(pl.qty)
    moq = pl.apply(lambda r: float(ss.loc[(r.supplier_id, r.sku_id), "moq"]), axis=1) if len(pl) else pd.Series(dtype=float)
    rep.add("planned_orders", "planned qty is 0 or >= MOQ", ((pl.qty > 0) & (pl.qty < moq - TOL)).sum())
    tot = pl.groupby(["supplier_id", "sku_id", "arrival_week"]).qty.sum()
    capv = num(cap.capacity_qty).reindex(tot.index)
    rep.add("planned_orders", "planned qty per supplier-SKU-week <= capacity", (tot > capv + TOL).sum())


def check_labelled_anomalies(d, rep):
    gt = d["ground_truth"]
    lab = lambda t: set(gt.record_id[gt.issue_type == t])
    po = d["purchase_order"]
    open_po = po[~po.status.isin(["CANCELLED", "RECEIVED"])]
    dup = open_po[open_po.duplicated("supplier_ref", keep="first")]
    rep.anomaly("INBOUND_DOUBLE_COUNTED: repeated supplier_ref", set(dup.po_id), lab("INBOUND_DOUBLE_COUNTED"))
    conv = set(map(tuple, d["uom_conversion"][["sku_id", "from_uom"]].values))
    fc = d["forecast_demand"]
    bad_fc = {i for i, s, u in zip(fc.demand_id, fc.sku_id, fc.uom) if (s, u) not in conv}
    bad_po = {i for i, s, u in zip(po.po_id, po.sku_id, po.uom) if (s, u) not in conv}
    rep.anomaly("UOM_MISMATCH: unit with no conversion", bad_fc | bad_po, lab("UOM_MISMATCH"))
    lt = d["lead_time"].set_index(["supplier_id", "sku_id", "location_id"]).lead_time_weeks.astype(int)
    L = pd.Series([lt.get((a, b, c)) for a, b, c in zip(open_po.supplier_id, open_po.sku_id, open_po.location_id)],
                  index=open_po.index)
    early = open_po[open_po.promised_arrival_week.map(WI) < open_po.order_week.map(WI) + L]
    rep.anomaly("LEAD_TIME_IGNORED: promised arrival < order + lead time", set(early.po_id), lab("LEAD_TIME_IGNORED"))
    # capacity: open, de-duplicated, convertible POs at their lead-time-correct promised week
    ok = open_po[~open_po.po_id.isin(dup.po_id) & ~open_po.po_id.isin(bad_po)].copy()
    Lok = pd.Series([lt.get((a, b, c)) for a, b, c in zip(ok.supplier_id, ok.sku_id, ok.location_id)], index=ok.index)
    ok["wk"] = np.maximum(ok.promised_arrival_week.map(WI), ok.order_week.map(WI) + Lok)
    fac = {(r.sku_id, r.from_uom): float(r.factor) for r in d["uom_conversion"].itertuples()}
    ok["qb"] = num(ok.qty) * [fac[(s, u)] for s, u in zip(ok.sku_id, ok.uom)]
    load = ok.groupby(["supplier_id", "sku_id", "wk"]).qb.sum()
    cap = d["supplier_capacity"].copy()
    cap["wk"] = cap.week.map(WI)
    cap = cap.set_index(["supplier_id", "sku_id", "wk"])
    over = load[load > num(cap.capacity_qty).reindex(load.index).fillna(np.inf) + TOL]
    rep.anomaly("SUPPLIER_CAPACITY_EXCEEDED: firm POs above weekly capacity",
                set(cap.capacity_id.reindex(over.index)), lab("SUPPLIER_CAPACITY_EXCEEDED"))
    sub = d["sku_substitute"]
    un = sub[sub.approved != "Y"]
    rep.anomaly("SUBSTITUTE_NOT_APPROVED: unapproved substitute rows",
                set(un.sku_id + ">" + un.substitute_sku_id), lab("SUBSTITUTE_NOT_APPROVED"))


def check_leakage(rep):
    src = (Path(__file__).parent / "plan.py").read_text()
    hits = re.findall(r"""["']ground_truth""", src)
    rep.add("leakage", "planning engine never references ground_truth", len(hits))
    gtcols = {"issue_type", "expected_decision", "case_id"}
    leaked = [t for t in TABLES if TABLES[t]["kind"] != "output" and gtcols & set(columns(t))]
    rep.add("leakage", "no ground-truth columns in input tables", len(leaked), leaked)


def validate(root: Path) -> dict:
    root = Path(root)
    d = load_all(root)
    rep = Report()
    check_schema(d, rep)
    check_fks(d, rep)
    check_ids_and_dates(d, rep)
    check_lifecycle(d, rep)
    pab = check_pab(d, rep)
    check_shortages(d, rep, pab)
    check_mitigations(d, rep, pab)
    check_labelled_anomalies(d, rep)
    check_leakage(rep)
    failed = [c for c in rep.checks if c["status"] == "FAIL"]
    by_cat = {}
    for c in rep.checks:
        x = by_cat.setdefault(c["category"], {"pass": 0, "fail": 0})
        x["pass" if c["status"] == "PASS" else "fail"] += 1
    summary = {"data": str(root), "overall": "PASS" if not failed else "FAIL",
               "checks_run": len(rep.checks), "checks_failed": len(failed),
               "by_category": by_cat, "failures": failed, "checks": rep.checks}
    (root / "reports").mkdir(exist_ok=True)
    (root / "reports" / "validation_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    a = ap.parse_args()
    s = validate(a.data)
    print(f"{s['overall']}: {s['checks_run'] - s['checks_failed']}/{s['checks_run']} checks passed")
    for c in s["failures"]:
        print(f"  FAIL [{c['category']}] {c['check']}: {c['violations']} {c['note']} {c['sample']}")
    raise SystemExit(0 if s["overall"] == "PASS" else 1)


if __name__ == "__main__":
    main()
