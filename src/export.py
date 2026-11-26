"""Export a dataset as a SQL seed (SQLite dump with FK enforcement) and JSON.

Loading into SQLite with PRAGMA foreign_keys=ON is itself an integrity check:
any orphan row would make the load fail.

Usage:
  python -m src.export --data data/starter
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

import pandas as pd

from .docs import render_sql
from .schema import TABLES
from .tableio import read_table

LOAD_ORDER = ["sku", "location", "supplier", "uom_conversion", "supplier_sku", "sku_location",
              "supplier_capacity", "lead_time", "sku_substitute", "bom", "forecast_demand", "inventory",
              "purchase_order", "purchase_order_event", "production_plan", "issue_log", "firm_receipt",
              "dependent_demand", "planned_order", "pab", "shortage", "shortage_cause", "mitigation_option"]


def export(root: Path) -> None:
    root = Path(root)
    out = root / "export"
    out.mkdir(exist_ok=True)
    con = sqlite3.connect(":memory:")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(render_sql())
    js = {}
    for t in LOAD_ORDER + ["ground_truth"]:
        sub = "ground_truth" if t == "ground_truth" else ("output" if TABLES[t]["kind"] == "output" else "input")
        df = read_table(root / sub, t).replace({"": None})
        df.to_sql(t, con, if_exists="append", index=False)
        js[t] = df.where(df.notna(), None).to_dict(orient="records")
    inserts: dict[str, list[str]] = {}
    for line in con.iterdump():
        if line.startswith('INSERT INTO "'):
            inserts.setdefault(line.split('"')[1], []).append(line)
    with open(out / "seed.sql", "w") as f:            # parents before children
        f.write("PRAGMA foreign_keys=ON;\nBEGIN TRANSACTION;\n")
        f.write(render_sql() + "\n")
        for t in LOAD_ORDER + ["ground_truth"]:
            f.write("\n".join(inserts.get(t, [])) + "\n")
        f.write("COMMIT;\n")
    (out / "seed.json").write_text(json.dumps(js, indent=1))
    print(f"wrote {out / 'seed.sql'} and {out / 'seed.json'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    export(ap.parse_args().data)


if __name__ == "__main__":
    main()
