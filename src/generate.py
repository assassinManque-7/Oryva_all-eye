"""Seeded synthetic data generator.

Order of generation (parents before children):
  1. masters: location, supplier, sku
  2. reference/bridges: bom, sku_location, supplier_sku, uom_conversion,
     lead_time, sku_substitute
  3. transactions: forecast_demand, inventory, purchase_order (+ events),
     production_plan
  4. derived: supplier_capacity (never below baseline firm POs), PO status and
     expected arrival (replayed from events)
  5. labelled edge cases injected on top of the valid baseline
  6. ground_truth written to a separate folder the engine never reads

Usage:
  python -m src.generate --seed 20261022 --scale starter --out data/starter
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from .config import week_label as WL
from .schema import TABLES
from .tableio import write_manifest, write_table

CITIES = ["Pune", "Nashik", "Nagpur", "Indore", "Bhopal", "Jaipur", "Lucknow", "Patna",
          "Ranchi", "Raipur", "Hubli", "Mysuru", "Guntur", "Warangal", "Madurai", "Coimbatore",
          "Kota", "Ujjain", "Rajkot", "Anand", "Karnal", "Hisar", "Bathinda", "Ludhiana",
          "Meerut", "Bareilly", "Gaya", "Cuttack", "Siliguri", "Jorhat"]
SUPPLIER_WORDS = ["Agro", "Krishi", "Bharat", "Green", "Kisan", "Sun", "Delta", "Prime",
                  "Ganga", "Vasudha", "Harit", "Annapurna"]
SUPPLIER_SUFFIX = ["Chem", "Inputs", "Industries", "Agritech", "Traders", "Polymers", "Seeds Co"]
CAT_NAMES = {
    "FERTILISER": ["Urea", "DAP", "NPK Blend", "Potash", "Zinc Sulphate", "SSP"],
    "SEEDS": ["Paddy Seed", "Wheat Seed", "Maize Hybrid", "Cotton Seed", "Tomato Seed", "Chilli Seed"],
    "PESTICIDE": ["Neem Oil", "Chlorpyrifos", "Mancozeb", "Imidacloprid", "Bio-Fungicide"],
    "IRRIGATION": ["Drip Lateral", "Sprinkler Head", "PVC Pipe", "Filter Unit", "Valve Kit"],
    "TOOLS": ["Sickle", "Hand Sprayer", "Spade", "Pruning Shear", "Soil Tester"],
    "FEED": ["Cattle Feed", "Poultry Feed", "Mineral Mix", "Fish Feed"],
}
CAT_COST = {"FERTILISER": 30, "SEEDS": 600, "PESTICIDE": 450, "IRRIGATION": 250,
            "TOOLS": 350, "FEED": 28}           # median INR per base unit
CAT_SEASON_AMP = {"FERTILISER": 0.35, "SEEDS": 0.45, "PESTICIDE": 0.3, "IRRIGATION": 0.15,
                  "TOOLS": 0.1, "FEED": 0.08}
CAT_SEASON_PHASE = {"FERTILISER": 10, "SEEDS": 5, "PESTICIDE": 18, "IRRIGATION": 0,
                    "TOOLS": 26, "FEED": 0}
KG_CATEGORIES = ("FERTILISER", "FEED")
MANUFACTURABLE = ("FERTILISER", "FEED", "PESTICIDE")
LOC_MULT = {"DC": 2.0, "STORE": 0.6, "PLANT": 1.0}
WEEKS = np.arange(1, C.HORIZON_WEEKS + 1)


def _round_up(x: float, step: int) -> int:
    return int(np.ceil(max(x, 1) / step) * step)


# =============================================================================
# 1. masters
# =============================================================================
def gen_locations(rng, n):
    n_plant = max(1, round(n * 0.1))
    n_dc = max(1, round(n * 0.3))
    types = ["PLANT"] * n_plant + ["DC"] * n_dc + ["STORE"] * (n - n_plant - n_dc)
    types = list(rng.permutation(types))
    rows = []
    for i in range(n):
        city = CITIES[i % len(CITIES)] + ("" if i < len(CITIES) else f" {i // len(CITIES) + 1}")
        rows.append({"location_id": f"LOC-{i + 1:03d}",
                     "location_name": f"{city} {types[i].title()}",
                     "location_type": types[i],
                     "region": C_REGION(rng)})
    return pd.DataFrame(rows)


def C_REGION(rng):
    return ["NORTH", "SOUTH", "EAST", "WEST"][rng.integers(0, 4)]


def gen_suppliers(rng, n):
    rel = np.clip(rng.beta(8, 1.6, n), 0.5, 0.99).round(3)
    rows = []
    for i in range(n):
        name = f"{SUPPLIER_WORDS[rng.integers(len(SUPPLIER_WORDS))]} " \
               f"{SUPPLIER_SUFFIX[rng.integers(len(SUPPLIER_SUFFIX))]} {i + 1}"
        rows.append({"supplier_id": f"SUP-{i + 1:04d}", "supplier_name": name,
                     "region": C_REGION(rng), "reliability_score": float(rel[i])})
    return pd.DataFrame(rows)


def gen_skus(rng, n):
    cats = list(CAT_NAMES)
    rows, level = [], {}
    for i in range(n):
        cat = cats[rng.integers(len(cats))]
        kg = cat in KG_CATEGORIES
        sid = f"SKU-{i + 1:06d}"
        base_name = CAT_NAMES[cat][rng.integers(len(CAT_NAMES[cat]))]
        manuf = cat in MANUFACTURABLE and rng.random() < 0.25
        rows.append({
            "sku_id": sid,
            "sku_name": f"{base_name} {'Blend ' if manuf else ''}#{i + 1}",
            "category": cat,
            "base_uom": "KG" if kg else "EA",
            "case_size": int(rng.choice([25, 50]) if kg else rng.choice([6, 10, 12, 24])),
            "unit_cost": float(round(CAT_COST[cat] * rng.lognormal(0, 0.35), 2)),
            "criticality": str(rng.choice(["A", "B", "C"], p=[0.2, 0.3, 0.5])),
            "is_manufactured": "Y" if manuf else "N",
        })
        # typical weekly demand per location, base units
        level[sid] = float(rng.lognormal(np.log(60), 0.7) * (15 if kg else 1))
    df = pd.DataFrame(rows)
    if (df.is_manufactured == "Y").sum() == 0:            # guarantee coverage
        idx = df.index[df.category.isin(MANUFACTURABLE)][0]
        df.loc[idx, "is_manufactured"] = "Y"
    return df, level


# =============================================================================
# 2. reference / bridges
# =============================================================================
def gen_bom(rng, skus):
    made = skus[skus.is_manufactured == "Y"]
    bought = skus[skus.is_manufactured == "N"]
    rows = []
    for _, p in made.iterrows():
        pool = bought[bought.category == p.category]
        if len(pool) < 3:
            pool = bought
        comps = rng.choice(pool.sku_id.values, size=min(len(pool), int(rng.integers(2, 4))), replace=False)
        for c in sorted(comps):
            rows.append({"parent_sku_id": p.sku_id, "component_sku_id": c,
                         "qty_per": float(round(rng.uniform(0.2, 1.0), 3))})
    return pd.DataFrame(rows, columns=["parent_sku_id", "component_sku_id", "qty_per"])


def gen_sku_location(rng, skus, locs, bom, lpr):
    plants = locs[locs.location_type == "PLANT"].location_id.values
    all_locs = locs.location_id.values
    pairs = {}
    made_plant = {}
    for _, s in skus.iterrows():
        if s.is_manufactured == "Y":
            plant = plants[rng.integers(len(plants))]
            made_plant[s.sku_id] = plant
            pairs[(s.sku_id, plant)] = True
        else:
            k = int(rng.integers(lpr[0], lpr[1] + 1))
            for loc in rng.choice(all_locs, size=min(k, len(all_locs)), replace=False):
                pairs[(s.sku_id, str(loc))] = True
    for _, b in bom.iterrows():                            # components needed at the plant
        pairs[(b.component_sku_id, made_plant[b.parent_sku_id])] = True
    df = pd.DataFrame(sorted(pairs), columns=["sku_id", "location_id"])
    return df, made_plant


def gen_supplier_sku(rng, skus, sups, level):
    rows = []
    sup_ids = sups.supplier_id.values
    for _, s in skus[skus.is_manufactured == "N"].iterrows():
        k = int(rng.choice([1, 2, 3], p=[0.4, 0.4, 0.2]))
        chosen = rng.choice(sup_ids, size=k, replace=False)
        moq = _round_up(level[s.sku_id] * rng.uniform(1.0, 3.0), int(s.case_size))
        for j, sup in enumerate(chosen):
            rows.append({"supplier_id": str(sup), "sku_id": s.sku_id,
                         "is_primary": "Y" if j == 0 else "N",
                         "moq": int(moq if j == 0 else _round_up(moq * rng.uniform(0.8, 1.5), int(s.case_size))),
                         "unit_price": float(round(s.unit_cost * rng.uniform(0.85, 1.0 if j == 0 else 1.25), 2)),
                         "effective_from": WL(1), "effective_to": WL(C.HORIZON_WEEKS)})
    return pd.DataFrame(rows)


def gen_uom_conversion(skus):
    rows = []
    for _, s in skus.iterrows():
        rows.append({"sku_id": s.sku_id, "from_uom": s.base_uom, "to_uom": s.base_uom, "factor": 1.0})
        rows.append({"sku_id": s.sku_id, "from_uom": "CASE", "to_uom": s.base_uom,
                     "factor": float(s.case_size)})
    return pd.DataFrame(rows)


def gen_lead_time(rng, sup_sku, sku_loc, sups, locs):
    sup_base = {r.supplier_id: int(rng.integers(1, 5)) for r in sups.itertuples()}
    sup_region = dict(zip(sups.supplier_id, sups.region))
    loc_region = dict(zip(locs.location_id, locs.region))
    m = sup_sku[["supplier_id", "sku_id"]].merge(sku_loc[["sku_id", "location_id"]], on="sku_id")
    m = m.sort_values(["supplier_id", "sku_id", "location_id"]).reset_index(drop=True)
    lt = []
    for r in m.itertuples():
        far = 0 if sup_region[r.supplier_id] == loc_region[r.location_id] else int(rng.integers(1, 3))
        lt.append(int(np.clip(sup_base[r.supplier_id] + far + rng.integers(0, 2), 1, 10)))
    m["lead_time_weeks"] = lt
    m["lead_time_id"] = [f"LT-{i + 1:06d}" for i in range(len(m))]
    m["effective_from"] = WL(1)
    m["effective_to"] = WL(C.HORIZON_WEEKS)
    return m


def gen_substitutes(rng, skus, sku_loc, frac=0.06):
    locs_of = sku_loc.groupby("sku_id").location_id.apply(set).to_dict()
    bought = skus[skus.is_manufactured == "N"]
    by_cat = bought.groupby("category").sku_id.apply(list).to_dict()
    rows = []
    for _, s in bought.iterrows():
        if rng.random() >= frac:
            continue
        cands = [c for c in by_cat[s.category]
                 if c != s.sku_id and locs_of.get(c, set()) & locs_of.get(s.sku_id, set())]
        if not cands:
            continue
        sub = cands[rng.integers(len(cands))]
        rows.append({"sku_id": s.sku_id, "substitute_sku_id": sub,
                     "ratio": float(round(rng.uniform(0.9, 1.2), 2)), "approved": "Y",
                     "effective_from": WL(1)})
    df = pd.DataFrame(rows, columns=["sku_id", "substitute_sku_id", "ratio", "approved", "effective_from"])
    return df.drop_duplicates(["sku_id", "substitute_sku_id"])


# =============================================================================
# 3. transactions
# =============================================================================
def pair_level(rng, sku_loc, skus, locs, level, bom):
    ltype = dict(zip(locs.location_id, locs.location_type))
    comp_at_plant = set(zip(bom.component_sku_id, bom.parent_sku_id))
    lvl = {}
    comps = set(bom.component_sku_id)
    for r in sku_loc.itertuples():
        mult = LOC_MULT[ltype[r.location_id]]
        if r.sku_id in comps and ltype[r.location_id] == "PLANT":
            mult *= 0.3            # mostly consumed by production, little direct sale
        lvl[(r.sku_id, r.location_id)] = level[r.sku_id] * mult * float(rng.lognormal(0, 0.3))
    return lvl


def gen_forecast(rng, sku_loc, skus, plvl):
    cat = dict(zip(skus.sku_id, skus.category))
    uom = dict(zip(skus.sku_id, skus.base_uom))
    frames = []
    for r in sku_loc.itertuples():
        c = cat[r.sku_id]
        base = plvl[(r.sku_id, r.location_id)]
        season = 1 + CAT_SEASON_AMP[c] * np.sin(2 * np.pi * (WEEKS + CAT_SEASON_PHASE[c]) / 52)
        noise = rng.normal(1.0, 0.15, len(WEEKS)).clip(0.4, None)
        spikes = np.where(rng.random(len(WEEKS)) < 0.04, rng.uniform(1.8, 3.5, len(WEEKS)), 1.0)
        qty = np.round(base * season * noise * spikes).astype(int)
        conf = np.clip(0.92 - 0.006 * (WEEKS - 1) + rng.normal(0, 0.05, len(WEEKS)), 0.3, 0.99).round(2)
        frames.append(pd.DataFrame({
            "demand_id": [f"DEM-{r.sku_id}-{r.location_id}-{WL(w)}" for w in WEEKS],
            "sku_id": r.sku_id, "location_id": r.location_id,
            "week": [WL(w) for w in WEEKS], "qty": qty, "uom": uom[r.sku_id], "confidence": conf}))
    return pd.concat(frames, ignore_index=True)


def gen_inventory(rng, sku_loc, skus, plvl, lead):
    """Most pairs hold roughly lead time + a buffer of stock; ~20% are running low."""
    uom = dict(zip(skus.sku_id, skus.base_uom))
    lt = {(r.supplier_id, r.sku_id, r.location_id): int(r.lead_time_weeks) for r in lead.itertuples()}
    rows = []
    for i, r in enumerate(sku_loc.itertuples()):
        L = lt.get((r.primary_supplier_id, r.sku_id, r.location_id), 2)
        weeks_cover = rng.uniform(0.3, 1.5) if rng.random() < 0.2 else L + rng.uniform(0.5, 3.0)
        rows.append({"inventory_id": f"INV-{i + 1:06d}", "sku_id": r.sku_id, "location_id": r.location_id,
                     "as_of_week": WL(C.AS_OF_WEEK),
                     "on_hand_qty": int(round(plvl[(r.sku_id, r.location_id)] * weeks_cover)),
                     "uom": uom[r.sku_id]})
    return pd.DataFrame(rows)


ALLOWED_TRANSITIONS = {
    ("", "PLACED"), ("PLACED", "CONFIRMED"), ("PLACED", "CANCELLED"),
    ("CONFIRMED", "SHIPPED"), ("CONFIRMED", "CANCELLED"), ("SHIPPED", "RECEIVED"),
    ("PLACED", "PLACED"), ("CONFIRMED", "CONFIRMED"), ("SHIPPED", "SHIPPED"),  # DELAYED keeps status
}


def _po_events(rng, order_w, promised_w, reliability, allow_delay=True, allow_cancel=True):
    """Simulate a PO's lifecycle up to the as-of week. Returns list of event dicts."""
    asof = C.AS_OF_WEEK
    ev = [("PLACED", "", "PLACED", order_w, 0, "order placed")]
    status, last = "PLACED", order_w
    delay = 0
    if order_w + 1 <= asof:
        ev.append(("CONFIRMED", status, "CONFIRMED", order_w + 1, 0, "supplier confirmed"))
        status, last = "CONFIRMED", order_w + 1
    if allow_cancel and rng.random() < 0.02:
        ev.append(("CANCELLED", status, "CANCELLED", last, 0, "cancelled by buyer"))
        return ev, promised_w
    if allow_delay and rng.random() < (1 - reliability) * 1.5:
        delay = int(rng.integers(1, C.MAX_PO_DELAY_WEEKS + 1))
        ev.append(("DELAYED", status, status, last, delay, "transport delay"))
    expected = promised_w + delay
    if status == "CONFIRMED" and expected - 1 <= asof:
        wk = max(last, expected - 1)
        if wk <= asof:
            ev.append(("SHIPPED", status, "SHIPPED", wk, 0, "dispatched"))
            status, last = "SHIPPED", wk
    if status == "SHIPPED" and expected < asof:
        ev.append(("RECEIVED", status, "RECEIVED", max(last, expected), 0, "goods received"))
    return ev, expected


def gen_purchase_orders(rng, n, sku_loc, skus, sup_sku, lead, plvl, sups):
    rel = dict(zip(sups.supplier_id, sups.reliability_score.astype(float)))
    case = dict(zip(skus.sku_id, skus.case_size.astype(int)))
    base = dict(zip(skus.sku_id, skus.base_uom))
    made = set(skus.sku_id[skus.is_manufactured == "Y"])
    lt = {(r.supplier_id, r.sku_id, r.location_id): int(r.lead_time_weeks) for r in lead.itertuples()}
    sups_of = sup_sku.groupby("sku_id").supplier_id.apply(list).to_dict()
    prim = dict(zip(sup_sku.sku_id[sup_sku.is_primary == "Y"], sup_sku.supplier_id[sup_sku.is_primary == "Y"]))
    moq = {(r.supplier_id, r.sku_id): int(r.moq) for r in sup_sku.itertuples()}

    pairs = [(r.sku_id, r.location_id) for r in sku_loc.itertuples() if r.sku_id not in made]
    w = np.array([plvl[p] for p in pairs]) ** 0.5
    idx = rng.choice(len(pairs), size=n, p=w / w.sum())
    pos = []
    for k, i in enumerate(idx):
        sku, loc = pairs[i]
        sup = prim[sku] if rng.random() < 0.8 else sups_of[sku][rng.integers(len(sups_of[sku]))]
        L = lt[(sup, sku, loc)]
        order_w = int(rng.integers(-6, C.AS_OF_WEEK + 1))
        qty_base = _round_up(max(plvl[(sku, loc)] * rng.uniform(2, 6), moq[(sup, sku)]), case[sku])
        in_cases = rng.random() < 0.35
        pos.append({"k_seq": k, "supplier_id": sup, "sku_id": sku, "location_id": loc,
                    "o_week": order_w, "p_week": order_w + L,
                    "qty": qty_base // case[sku] if in_cases else qty_base,
                    "uom": "CASE" if in_cases else base[sku]})
    po = pd.DataFrame(pos).sort_values(["o_week", "sku_id", "location_id", "supplier_id", "k_seq"])
    po = po.reset_index(drop=True)
    po["po_id"] = [f"PO-2026-{i + 1:06d}" for i in range(len(po))]
    po["supplier_ref"] = [f"CONF-{s}-{i + 1:06d}" for i, s in enumerate(po.supplier_id)]
    events = []
    for r in po.itertuples():
        ev, _ = _po_events(rng, r.o_week, r.p_week, rel[r.supplier_id])
        events += [_ev_row(r.po_id, j + 1, e) for j, e in enumerate(ev)]
    return po, events


def _ev_row(po_id, seq, e):
    etype, frm, to, wk, delay, reason = e
    return {"po_id": po_id, "event_seq": seq, "event_week": wk, "event_type": etype,
            "from_status": frm, "to_status": to, "delay_weeks": delay, "reason": reason}


def gen_production(rng, made_plant, forecast, plvl):
    fc = forecast.set_index(["sku_id", "location_id"])
    rows = []
    constrained = {s for s in sorted(made_plant) if rng.random() < 0.25}
    for sku in sorted(made_plant):
        plant = made_plant[sku]
        lvl = plvl[(sku, plant)]
        dem = fc.loc[(sku, plant)].sort_values("week").qty.values
        capf = rng.uniform(0.7, 0.95) if sku in constrained else rng.uniform(1.15, 1.4)
        for w, d in zip(WEEKS, dem):
            rows.append({"sku_id": sku, "location_id": plant, "week": WL(w),
                         "planned_qty": int(round(d * rng.uniform(0.95, 1.15))),
                         "capacity_qty": int(round(lvl * capf * rng.uniform(0.95, 1.05)))})
    df = pd.DataFrame(rows).sort_values(["sku_id", "location_id", "week"]).reset_index(drop=True)
    df["production_id"] = [f"PP-2026-{i + 1:06d}" for i in range(len(df))]
    return df


# =============================================================================
# 4. derived
# =============================================================================
def to_base(qty, uom, sku, conv):
    f = conv.get((sku, uom))
    return None if f is None else qty * f


def replay_po(po, events):
    """Derive status and expected arrival from the event history."""
    ev = pd.DataFrame(events).sort_values(["po_id", "event_seq"])
    last = ev.groupby("po_id").to_status.last()
    delay = ev.groupby("po_id").delay_weeks.sum()
    po = po.copy()
    po["status"] = po.po_id.map(last)
    po["e_week"] = po.p_week + po.po_id.map(delay).fillna(0).astype(int)
    return po


def gen_capacity(rng, sup_sku, sku_loc, plvl, po, conv, bom, made_plant):
    """Weekly capacity; never below MOQ or the baseline firm POs promised for that week."""
    tot = {}
    for (sku, loc), v in plvl.items():
        tot[sku] = tot.get(sku, 0) + v
    for b in bom.itertuples():                      # components also feed production
        tot[b.component_sku_id] += plvl[(b.parent_sku_id, made_plant[b.parent_sku_id])] * b.qty_per
    rows = []
    for r in sup_sku.itertuples():
        tight = rng.random() < 0.15
        f = rng.uniform(0.8, 1.1) if tight else rng.uniform(2.0, 3.0)
        base = max(tot.get(r.sku_id, 0) * f, r.moq * 1.25)
        dips = np.where(rng.random(len(WEEKS)) < 0.05, 0.5, 1.0)
        cap = np.round(base * dips * rng.uniform(0.95, 1.05, len(WEEKS))).astype(int)
        rows.append(pd.DataFrame({"supplier_id": r.supplier_id, "sku_id": r.sku_id,
                                  "week_i": WEEKS, "capacity_qty": cap}))
    cap = pd.concat(rows, ignore_index=True)
    # raise capacity to cover the baseline open POs (baseline must be valid)
    open_po = po[~po.status.isin(["CANCELLED", "RECEIVED"]) & (po.p_week >= 1)].copy()
    open_po["qb"] = [to_base(q, u, s, conv) for q, u, s in zip(open_po.qty, open_po.uom, open_po.sku_id)]
    need = open_po.groupby(["supplier_id", "sku_id", "p_week"]).qb.sum().rename("need").reset_index()
    need = need.rename(columns={"p_week": "week_i"})
    cap = cap.merge(need, on=["supplier_id", "sku_id", "week_i"], how="left")
    cap["capacity_qty"] = np.maximum(cap.capacity_qty, np.ceil(cap.need.fillna(0))).astype(int)
    cap = cap.drop(columns="need").sort_values(["supplier_id", "sku_id", "week_i"]).reset_index(drop=True)
    cap["capacity_id"] = [f"CAP-{i + 1:07d}" for i in range(len(cap))]
    cap["week"] = cap.week_i.map(WL)
    return cap


# =============================================================================
# 5. labelled edge cases
# =============================================================================
def inject_edge_cases(rng, n, po, events, forecast, cap, lead, sup_sku, subs, sku_loc, skus, sups):
    gt = []
    used = set()
    rel = dict(zip(sups.supplier_id, sups.reliability_score.astype(float)))
    lt = {(r.supplier_id, r.sku_id, r.location_id): (int(r.lead_time_weeks), r.lead_time_id)
          for r in lead.itertuples()}
    base_uom = dict(zip(skus.sku_id, skus.base_uom))
    next_po = len(po) + 1
    delayed = {e["po_id"] for e in events if e["event_type"] == "DELAYED"}
    is_open = ~po.status.isin(["CANCELLED", "RECEIVED"]) & (po.e_week >= 1)

    def add(issue, entity, rec, related, decision):
        gt.append({"issue_type": issue, "entity": entity, "record_id": rec,
                   "related_ids": related, "expected_decision": decision})

    # -- UOM_MISMATCH: half on forecast rows, half on open POs
    n_fc = n // 2
    fc_idx = rng.choice(len(forecast), size=n_fc, replace=False)
    for i in sorted(fc_idx):
        forecast.loc[i, "uom"] = "PALLET"
        add("UOM_MISMATCH", "forecast_demand", forecast.loc[i, "demand_id"], forecast.loc[i, "sku_id"],
            "exclude row from PAB and flag")
    cand = po.index[is_open].tolist()
    for i in rng.choice(cand, size=n - n_fc, replace=False):
        po.loc[i, "uom"] = "PALLET"
        used.add(po.loc[i, "po_id"])
        add("UOM_MISMATCH", "purchase_order", po.loc[i, "po_id"], po.loc[i, "sku_id"],
            "exclude PO from receipts and flag")

    # -- INBOUND_DOUBLE_COUNTED: duplicate an open PO under a new po_id, same supplier_ref
    cand = [i for i in po.index[is_open] if po.loc[i, "po_id"] not in used]
    new_rows, new_events = [], []
    for i in sorted(rng.choice(cand, size=n, replace=False)):
        src = po.loc[i].to_dict()
        used.add(src["po_id"])
        dup = dict(src, po_id=f"PO-2026-{next_po:06d}", _k=-1)
        next_po += 1
        new_rows.append(dup)
        for e in [e for e in events if e["po_id"] == src["po_id"]]:
            new_events.append(dict(e, po_id=dup["po_id"]))
        add("INBOUND_DOUBLE_COUNTED", "purchase_order", dup["po_id"], src["po_id"],
            "count once; ignore duplicate")

    # -- LEAD_TIME_IGNORED: promised arrival earlier than lead time allows
    cand = [i for i in po.index[is_open]
            if po.loc[i, "po_id"] not in used and po.loc[i, "po_id"] not in delayed
            and po.loc[i, "status"] in ("PLACED", "CONFIRMED")
            and max(po.loc[i, "o_week"] + 1, 1) < po.loc[i, "p_week"]]
    for i in sorted(rng.choice(cand, size=min(n, len(cand)), replace=False)):
        r = po.loc[i]
        used.add(r.po_id)
        new_p = max(int(r.o_week) + 1, 1)
        po.loc[i, "p_week"] = new_p
        po.loc[i, "e_week"] = new_p
        add("LEAD_TIME_IGNORED", "purchase_order", r.po_id,
            lt[(r.supplier_id, r.sku_id, r.location_id)][1],
            "move receipt to order_week + lead_time and flag")

    # -- SUPPLIER_CAPACITY_EXCEEDED: extra PO pushes a supplier-SKU-week over capacity
    sl = sku_loc.groupby("sku_id").location_id.apply(list).to_dict()
    open_now = po[is_open & ~po.po_id.isin(used)]
    cap_idx = cap.set_index(["supplier_id", "sku_id", "week_i"])
    picked = set()
    ss = sup_sku.sample(frac=1.0, random_state=int(rng.integers(1 << 31))).itertuples()
    for r in ss:
        if len(picked) >= n:
            break
        loc = sl[r.sku_id][0]
        L, _ = lt[(r.supplier_id, r.sku_id, loc)]
        week = int(rng.integers(2, L + 2))       # order_week = week - L <= as-of
        key = (r.supplier_id, r.sku_id, week)
        if key in picked or key not in cap_idx.index:
            continue
        picked.add(key)
        capacity = int(cap_idx.loc[key, "capacity_qty"])
        existing = open_now[(open_now.supplier_id == r.supplier_id) & (open_now.sku_id == r.sku_id)
                            & (open_now.p_week == week)]
        cur = sum(q * (1 if u == base_uom[r.sku_id] else int(skus.set_index("sku_id").loc[r.sku_id, "case_size"]))
                  for q, u in zip(existing.qty, existing.uom))
        extra = max(capacity - cur, 0) + max(int(capacity * rng.uniform(0.2, 0.5)), 1)
        pid = f"PO-2026-{next_po:06d}"
        next_po += 1
        new_rows.append({"k_seq": -1, "supplier_id": r.supplier_id, "sku_id": r.sku_id, "location_id": loc,
                         "o_week": week - L, "p_week": week, "e_week": week, "qty": int(extra),
                         "uom": base_uom[r.sku_id], "po_id": pid,
                         "supplier_ref": f"CONF-{r.supplier_id}-X{next_po:06d}", "status": None})
        ev, _ = _po_events(rng, week - L, week, rel[r.supplier_id], allow_delay=False, allow_cancel=False)
        new_events += [_ev_row(pid, j + 1, e) for j, e in enumerate(ev)]
        related = ";".join(list(existing.po_id) + [pid])
        add("SUPPLIER_CAPACITY_EXCEEDED", "supplier_capacity", cap_idx.loc[key, "capacity_id"], related,
            "cap receipts at capacity; defer overflow and flag")

    # -- SUBSTITUTE_NOT_APPROVED: an unapproved substitute pairing
    locs_of = sku_loc.groupby("sku_id").location_id.apply(set).to_dict()
    bought = skus[skus.is_manufactured == "N"]
    existing_pairs = set(zip(subs.sku_id, subs.substitute_sku_id))
    sub_rows = []
    for sku in rng.permutation(bought.sku_id.values):
        if len(sub_rows) >= n:
            break
        cat = bought.set_index("sku_id").loc[sku, "category"]
        cands = [c for c in bought.sku_id[bought.category == cat]
                 if c != sku and (sku, c) not in existing_pairs
                 and locs_of.get(c, set()) & locs_of.get(sku, set())]
        if not cands:
            continue
        c = sorted(cands)[0]
        existing_pairs.add((sku, c))
        sub_rows.append({"sku_id": sku, "substitute_sku_id": c, "ratio": 1.0, "approved": "N",
                         "effective_from": WL(1)})
        add("SUBSTITUTE_NOT_APPROVED", "sku_substitute", f"{sku}>{c}", sku,
            "never propose; mitigation infeasible")
    subs = pd.concat([subs, pd.DataFrame(sub_rows)], ignore_index=True)

    po = pd.concat([po, pd.DataFrame(new_rows)], ignore_index=True)
    events = events + new_events
    gtdf = pd.DataFrame(gt)
    gtdf.insert(0, "case_id", [f"GT-{i + 1:04d}" for i in range(len(gtdf))])
    return po, events, forecast, subs, gtdf


# =============================================================================
# main
# =============================================================================
def generate(seed: int, scale_name: str, out: Path, compress: bool | None = None) -> dict:
    scale = C.SCALES[scale_name]
    compress = (scale_name == "full") if compress is None else compress
    rng = np.random.default_rng(seed)

    locs = gen_locations(rng, scale.n_locations)
    sups = gen_suppliers(rng, scale.n_suppliers)
    skus, level = gen_skus(rng, scale.n_skus)
    bom = gen_bom(rng, skus)
    sku_loc, made_plant = gen_sku_location(rng, skus, locs, bom, scale.locations_per_sku)
    sup_sku = gen_supplier_sku(rng, skus, sups, level)
    prim = dict(zip(sup_sku.sku_id[sup_sku.is_primary == "Y"], sup_sku.supplier_id[sup_sku.is_primary == "Y"]))
    sku_loc["primary_supplier_id"] = sku_loc.sku_id.map(prim).fillna("")
    conv_df = gen_uom_conversion(skus)
    conv = {(r.sku_id, r.from_uom): float(r.factor) for r in conv_df.itertuples()}
    lead = gen_lead_time(rng, sup_sku, sku_loc, sups, locs)
    subs = gen_substitutes(rng, skus, sku_loc)

    plvl = pair_level(rng, sku_loc, skus, locs, level, bom)
    forecast = gen_forecast(rng, sku_loc, skus, plvl)
    inventory = gen_inventory(rng, sku_loc, skus, plvl, lead)
    po, events = gen_purchase_orders(rng, scale.n_pos, sku_loc, skus, sup_sku, lead, plvl, sups)
    po = replay_po(po, events)
    production = gen_production(rng, made_plant, forecast, plvl)
    cap = gen_capacity(rng, sup_sku, sku_loc, plvl, po, conv, bom, made_plant)

    po, events, forecast, subs, gt = inject_edge_cases(
        rng, scale.edge_cases_per_type, po, events, forecast, cap, lead, sup_sku, subs, sku_loc, skus, sups)
    po = replay_po(po.drop(columns=["status", "e_week"]), events)

    po["order_week"] = po.o_week.map(WL)
    po["promised_arrival_week"] = po.p_week.map(WL)
    po["expected_arrival_week"] = po.e_week.map(WL)
    ev = pd.DataFrame(events).sort_values(["po_id", "event_seq"]).reset_index(drop=True)
    ev["event_id"] = [f"POE-{i + 1:07d}" for i in range(len(ev))]
    ev["event_week"] = ev.event_week.map(WL)

    tables = {
        "location": locs, "supplier": sups, "sku": skus, "bom": bom, "sku_location": sku_loc,
        "supplier_sku": sup_sku, "uom_conversion": conv_df, "lead_time": lead,
        "sku_substitute": subs, "forecast_demand": forecast, "inventory": inventory,
        "purchase_order": po, "purchase_order_event": ev, "production_plan": production,
        "supplier_capacity": cap,
    }
    out = Path(out)
    for name, df in tables.items():
        write_table(df, out / "input", name, compress)
    write_table(gt, out / "ground_truth", "ground_truth", compress=False)
    meta = {"seed": seed, "scale": scale_name, "generator_version": C.GENERATOR_VERSION,
            "command": f"python -m src.generate --seed {seed} --scale {scale_name} --out {out}",
            "as_of_week": WL(C.AS_OF_WEEK),
            "sources": "Fully synthetic. No external data used; category names and Indian city names "
                       "are generic reference vocabulary only."}
    write_manifest(out, meta)
    return {k: len(v) for k, v in tables.items()} | {"ground_truth": len(gt)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seed", type=int, default=C.DEFAULT_SEED)
    ap.add_argument("--scale", choices=list(C.SCALES), default="starter")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--compress", action=argparse.BooleanOptionalAction, default=None,
                    help="gzip CSVs (default: on for full, off for starter)")
    a = ap.parse_args()
    counts = generate(a.seed, a.scale, a.out, a.compress)
    print(json.dumps(counts, indent=2))


if __name__ == "__main__":
    main()
