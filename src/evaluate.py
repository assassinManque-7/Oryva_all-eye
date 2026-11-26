"""Score the engine against ground truth and report planning metrics.

Detection: an engine issue matches a ground-truth case when issue_type and
record_id are equal. Precision = matched / issues raised; recall = matched /
cases planted.

Usage:
  python -m src.evaluate --data data/starter
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from .schema import ISSUE_TYPES
from .tableio import read_table


def evaluate(root: Path) -> dict:
    root = Path(root)
    gt = read_table(root / "ground_truth", "ground_truth")
    iss = read_table(root / "output", "issue_log")
    sh = read_table(root / "output", "shortage")
    ca = read_table(root / "output", "shortage_cause")
    mit = read_table(root / "output", "mitigation_option")
    pab = read_table(root / "output", "pab")
    pl = read_table(root / "output", "planned_order")

    det = {}
    for t in ISSUE_TYPES:
        g = set(gt.record_id[gt.issue_type == t])
        e = set(iss.record_id[iss.issue_type == t])
        tp = len(g & e)
        det[t] = {"planted": len(g), "flagged": len(e), "true_positive": tp,
                  "false_positive": len(e - g), "missed": len(g - e),
                  "precision": round(tp / len(e), 4) if e else None,
                  "recall": round(tp / len(g), 4) if g else None,
                  "missed_ids": sorted(g - e)[:10], "false_positive_ids": sorted(e - g)[:10]}
    g_all = set(zip(gt.issue_type, gt.record_id))
    e_all = set(zip(iss.issue_type, iss.record_id))
    tp = len(g_all & e_all)

    num = lambda s: pd.to_numeric(s)
    rec = mit[mit.recommended == "Y"]
    pairs = pab[["sku_id", "location_id"]].drop_duplicates()
    short_pairs = sh[["sku_id", "location_id"]].drop_duplicates()
    peak = num(sh.peak_deficit).sum()
    covered = num(rec.units_covered).sum()
    metrics = {
        "sku_locations": len(pairs),
        "sku_locations_with_shortage": len(short_pairs),
        "share_with_shortage": round(len(short_pairs) / len(pairs), 4),
        "shortages": len(sh),
        "shortages_in_firm_zone": int((sh.in_firm_zone == "Y").sum()),
        "total_shortfall_value_inr": round(num(sh.shortfall_value).sum(), 2),
        "avg_causes_per_shortage": round(len(ca) / len(sh), 2) if len(sh) else 0,
        "shortages_explained_pct": round(sh.shortage_id.isin(ca.shortage_id).mean() * 100, 2) if len(sh) else 100,
        "cause_mix_shortages": ca.drop_duplicates(["shortage_id", "cause_code"]).cause_code.value_counts().to_dict(),
        "planned_orders": len(pl),
        "planned_orders_capped_pct": round((pl.capped_by_capacity == "Y").mean() * 100, 2) if len(pl) else 0,
        "mitigation_options": len(mit),
        "feasible_options_pct": round((mit.feasible == "Y").mean() * 100, 2) if len(mit) else 0,
        "recommended_mix": rec.mitigation_type.value_counts().to_dict(),
        "units_recoverable_by_recommended_pct": round(covered / peak * 100, 2) if peak else 100,
        "recommended_cost_inr": round(num(rec.total_cost).sum(), 2),
    }
    out = {"detection": {"overall": {"planted": len(g_all), "flagged": len(e_all), "true_positive": tp,
                                     "precision": round(tp / len(e_all), 4) if e_all else None,
                                     "recall": round(tp / len(g_all), 4) if g_all else None},
                         "by_type": det},
           "planning": metrics}
    (root / "reports").mkdir(exist_ok=True)
    (root / "reports" / "evaluation.json").write_text(json.dumps(out, indent=2) + "\n")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    a = ap.parse_args()
    r = evaluate(a.data)
    print(json.dumps({"detection": r["detection"]["overall"], "planning": r["planning"]}, indent=2))


if __name__ == "__main__":
    main()
