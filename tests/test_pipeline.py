"""End-to-end: generate -> plan -> validate -> evaluate on a starter dataset,
plus mutation tests proving the validator catches broken data."""
import shutil
from pathlib import Path

import pandas as pd
import pytest

from src.config import DEFAULT_SEED
from src.evaluate import evaluate
from src.generate import generate
from src.plan import run
from src.tableio import sha256
from src.validate import validate


@pytest.fixture(scope="module")
def starter(tmp_path_factory):
    root = tmp_path_factory.mktemp("starter")
    generate(DEFAULT_SEED, "starter", root)
    run(root, compress=False)
    return root


def _copy(src: Path, tmp_path: Path) -> Path:
    dst = tmp_path / "copy"
    shutil.copytree(src, dst)
    return dst


def _fails(root: Path, check_substring: str) -> bool:
    s = validate(root)
    return any(check_substring in c["check"] for c in s["failures"])


def test_clean_run_passes_all_checks(starter):
    s = validate(starter)
    assert s["overall"] == "PASS", s["failures"]


def test_engine_detects_every_planted_case_and_nothing_else(starter):
    e = evaluate(starter)["detection"]
    assert e["overall"]["recall"] == 1.0
    assert e["overall"]["precision"] == 1.0
    for t, v in e["by_type"].items():
        assert v["planted"] > 0, f"no {t} cases planted"


def test_every_shortage_has_a_cause_and_recommendation(starter):
    sh = pd.read_csv(starter / "output" / "shortage.csv")
    ca = pd.read_csv(starter / "output" / "shortage_cause.csv")
    mit = pd.read_csv(starter / "output" / "mitigation_option.csv")
    assert len(sh) > 0
    assert sh.shortage_id.isin(ca.shortage_id).all()
    assert (mit[mit.recommended == "Y"].groupby("shortage_id").size() == 1).all()


def test_same_seed_is_byte_identical_and_other_seed_differs(tmp_path):
    a, b, c = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    generate(DEFAULT_SEED, "starter", a)
    generate(DEFAULT_SEED, "starter", b)
    generate(DEFAULT_SEED + 1, "starter", c)
    files = sorted(p.relative_to(a) for p in a.rglob("*.csv"))
    assert files
    for f in files:
        assert sha256(a / f) == sha256(b / f), f
    assert any(sha256(a / f) != sha256(c / f) for f in files)


# --- mutation tests: break one thing, the validator must notice -------------
def test_validator_catches_broken_pab_arithmetic(starter, tmp_path):
    root = _copy(starter, tmp_path)
    p = root / "output" / "pab.csv"
    df = pd.read_csv(p)
    df.loc[10, "closing"] += 5
    df.to_csv(p, index=False)
    assert _fails(root, "closing = opening")


def test_validator_catches_orphan_foreign_key(starter, tmp_path):
    root = _copy(starter, tmp_path)
    p = root / "input" / "purchase_order.csv"
    df = pd.read_csv(p, dtype=str)
    df.loc[0, "supplier_id"] = "SUP-9999"
    df.to_csv(p, index=False)
    assert _fails(root, "purchase_order.supplier_id -> supplier")


def test_validator_catches_unlabelled_anomaly(starter, tmp_path):
    root = _copy(starter, tmp_path)
    p = root / "input" / "sku_substitute.csv"
    df = pd.read_csv(p, dtype=str)
    df.loc[0, "approved"] = "N"          # an unapproved substitute nobody labelled
    df.to_csv(p, index=False)
    assert _fails(root, "SUBSTITUTE_NOT_APPROVED")


def test_validator_catches_illegal_lifecycle(starter, tmp_path):
    root = _copy(starter, tmp_path)
    p = root / "input" / "purchase_order_event.csv"
    df = pd.read_csv(p, dtype=str, keep_default_na=False)
    i = df.index[df.event_type == "RECEIVED"][0]
    df.loc[i, "to_status"] = "PLACED"
    df.to_csv(p, index=False)
    assert _fails(root, "every transition is allowed")


def test_validator_catches_missing_cause(starter, tmp_path):
    root = _copy(starter, tmp_path)
    p = root / "output" / "shortage_cause.csv"
    df = pd.read_csv(p, dtype=str)
    first = df.shortage_id.iloc[0]
    df[df.shortage_id != first].to_csv(p, index=False)
    assert _fails(root, "explainable cause")


def test_validator_catches_unapproved_substitute_offered(starter, tmp_path):
    root = _copy(starter, tmp_path)
    p = root / "output" / "mitigation_option.csv"
    df = pd.read_csv(p, dtype=str, keep_default_na=False)
    i = df.index[(df.mitigation_type == "SUBSTITUTE") & (df.rejection_reason == "UNAPPROVED_SUBSTITUTE")]
    if len(i) == 0:
        pytest.skip("no unapproved substitute reached a shortage in this sample")
    df.loc[i[0], ["feasible", "rejection_reason"]] = ["Y", ""]
    df.to_csv(p, index=False)
    assert _fails(root, "approved = Y")


def test_engine_never_reads_ground_truth():
    src = (Path(__file__).parents[1] / "src" / "plan.py").read_text()
    assert '"ground_truth' not in src and "'ground_truth" not in src
