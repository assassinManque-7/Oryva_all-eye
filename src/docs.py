"""Render docs/data_dictionary.md and docs/schema.sql from src/schema.py.

Usage:
  python -m src.docs
"""
from __future__ import annotations

from pathlib import Path

from .schema import TABLES

ROOT = Path(__file__).resolve().parents[1]
SQL_TYPE = {"str": "TEXT", "int": "INTEGER", "float": "REAL"}


def _allowed(a):
    if a is None:
        return ""
    if isinstance(a, str):
        return f"regex `{a}`"
    if isinstance(a, tuple) and a and isinstance(a[0], str):
        return ", ".join(a)
    return f"{a[0]:g} to {a[1]:g}"


def _fk_text(spec):
    out = []
    for cols, tgt in spec["fks"].items():
        cols = "+".join(cols) if isinstance(cols, tuple) else cols
        out.append(f"`{cols}` → `{tgt}`")
    return "; ".join(out) or "none"


def render_md() -> str:
    lines = ["# Data dictionary", "",
             "Generated from `src/schema.py` (the same definitions drive the generator and the validator).",
             "All quantities in planning outputs are in the SKU's **base unit** (`sku.base_uom`). "
             "Weeks are ISO weeks `YYYYWww`; the plan is made at the start of 2026W01.", "",
             "| Table | Kind | Primary key | Foreign keys |", "|---|---|---|---|"]
    for t, s in TABLES.items():
        lines.append(f"| [`{t}`](#{t}) | {s['kind']} | `{'+'.join(s['pk'])}` | {_fk_text(s)} |")
    lines += ["", "**Kinds:** master = independent business objects; bridge = many-to-many pairing; "
              "reference/child = facts hanging off a parent; transaction = things planned or ordered at a time; "
              "event = append-only history; output = computed by the planning engine.", ""]
    for t, s in TABLES.items():
        lines += [f"## {t}", "", s["desc"], "",
                  f"- **Kind:** {s['kind']}  ",
                  f"- **Primary key:** `{'+'.join(s['pk'])}`  ",
                  f"- **Foreign keys:** {_fk_text(s)}  "]
        if s.get("unique"):
            lines.append(f"- **Also unique:** " + "; ".join("`" + "+".join(u) + "`" for u in s["unique"]) + "  ")
        lines += ["", "| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |",
                  "|---|---|---|---|---|---|---|"]
        for name, typ, req, allowed, unit, uniq, rule in s["fields"]:
            lines.append(f"| `{name}` | {typ} | {'yes' if req else 'no'} | {_allowed(allowed)} | {unit} | "
                         f"{'yes' if uniq or s['pk'] == [name] else ''} | {rule} |")
        lines.append("")
    lines += ["## ground_truth", "",
              "Separate answer key in `ground_truth/ground_truth.csv`. Read only by `validate.py` and "
              "`evaluate.py`, never by `plan.py`.", "",
              "| Field | Meaning |", "|---|---|",
              "| `case_id` | GT-0001… |", "| `issue_type` | one of the five planted anomaly types |",
              "| `entity` | table holding the anomalous record |", "| `record_id` | the anomalous record |",
              "| `related_ids` | other records involved (original PO, lead-time row, POs over capacity, …) |",
              "| `expected_decision` | what a correct engine should do |", ""]
    return "\n".join(lines)


def render_sql() -> str:
    out = ["-- Generated from src/schema.py. SQLite / PostgreSQL compatible DDL.", ""]
    for t, s in TABLES.items():
        cols = []
        for name, typ, req, allowed, *_ in s["fields"]:
            c = f"  {name} {SQL_TYPE[typ]}{' NOT NULL' if req else ''}"
            if isinstance(allowed, tuple) and allowed and isinstance(allowed[0], str):
                vals = ", ".join(f"'{v}'" for v in allowed)
                c += f" CHECK ({name} IN ({vals}){'' if req else f' OR {name} IS NULL'})"
            cols.append(c)
        cols.append(f"  PRIMARY KEY ({', '.join(s['pk'])})")
        for u in s.get("unique", []):
            cols.append(f"  UNIQUE ({', '.join(u)})")
        for k, tgt in s["fks"].items():
            k = list(k) if isinstance(k, tuple) else [k]
            if "." in tgt:
                pt, pc = tgt.split(".")
                pcs = [pc]
            else:
                pt, pcs = tgt, TABLES[tgt]["pk"]
            cols.append(f"  FOREIGN KEY ({', '.join(k)}) REFERENCES {pt} ({', '.join(pcs)})")
        out += [f"CREATE TABLE {t} (", ",\n".join(cols), ");", ""]
    out += ["CREATE TABLE ground_truth (", "  case_id TEXT PRIMARY KEY,", "  issue_type TEXT NOT NULL,",
            "  entity TEXT NOT NULL,", "  record_id TEXT NOT NULL,", "  related_ids TEXT,",
            "  expected_decision TEXT NOT NULL", ");", ""]
    return "\n".join(out)


def main():
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / "data_dictionary.md").write_text(render_md())
    (ROOT / "docs" / "schema.sql").write_text(render_sql())
    print("wrote docs/data_dictionary.md and docs/schema.sql")


if __name__ == "__main__":
    main()
