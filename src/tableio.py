"""Deterministic CSV read/write so reruns with the same seed are byte-identical."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from .schema import TABLES, columns


def _sort_keys(table: str, df: pd.DataFrame) -> list[str]:
    pk = TABLES[table]["pk"] if table in TABLES else []
    return [c for c in pk if c in df.columns] or list(df.columns)


def write_table(df: pd.DataFrame, out_dir: Path, table: str, compress: bool = False) -> Path:
    """Write a table in data-dictionary column order, sorted by PK, floats rounded."""
    out_dir.mkdir(parents=True, exist_ok=True)
    if table in TABLES:
        df = df[columns(table)]
    df = df.sort_values(_sort_keys(table, df), kind="mergesort").reset_index(drop=True)
    for c in df.columns:
        if pd.api.types.is_float_dtype(df[c]):
            df[c] = df[c].round(4)
    path = out_dir / (f"{table}.csv.gz" if compress else f"{table}.csv")
    if compress:
        df.to_csv(path, index=False, lineterminator="\n",
                  compression={"method": "gzip", "mtime": 0, "compresslevel": 6})
    else:
        df.to_csv(path, index=False, lineterminator="\n")
    return path


def read_table(data_dir: Path, table: str) -> pd.DataFrame:
    for name in (f"{table}.csv", f"{table}.csv.gz"):
        p = Path(data_dir) / name
        if p.exists():
            return pd.read_csv(p, dtype=str, keep_default_na=False, na_values=[])
    raise FileNotFoundError(f"{table} not found in {data_dir}")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_manifest(root: Path, meta: dict) -> Path:
    """List every data file under root with row count and SHA-256."""
    files = []
    for p in sorted(root.rglob("*.csv*")):
        n = len(pd.read_csv(p, dtype=str, usecols=[0]))
        files.append({"file": str(p.relative_to(root)), "rows": n, "sha256": sha256(p)})
    manifest = {**meta, "files": files}
    path = root / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return path
