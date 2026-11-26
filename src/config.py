"""Scale presets, planning constants and week helpers.

Every number that shapes the dataset or the planning rules lives here, so a
reviewer can see all assumptions in one place.
"""
from __future__ import annotations

from dataclasses import dataclass

DEFAULT_SEED = 20261022
GENERATOR_VERSION = "1.0.0"

# Planning "today": the plan is made at the start of this week.
AS_OF_WEEK = 1          # 2026W01
HORIZON_WEEKS = 52      # 2026W01 .. 2026W52
PLAN_YEAR = 2026


@dataclass(frozen=True)
class Scale:
    name: str
    n_skus: int
    n_locations: int
    n_suppliers: int
    n_pos: int
    edge_cases_per_type: int
    locations_per_sku: tuple[int, int]   # inclusive range for assortment size


SCALES = {
    "starter": Scale("starter", n_skus=60, n_locations=6, n_suppliers=15,
                     n_pos=250, edge_cases_per_type=4, locations_per_sku=(2, 3)),
    "full": Scale("full", n_skus=3000, n_locations=50, n_suppliers=500,
                  n_pos=10000, edge_cases_per_type=20, locations_per_sku=(2, 6)),
}

# --- planning rules (documented in README / design note) -------------------
CRITICALITY_WEIGHT = {"A": 3, "B": 2, "C": 1}
SPIKE_FACTOR = 1.5            # demand > 1.5x trailing average = spike
SPIKE_LOOKBACK = 8            # weeks
LOW_CONFIDENCE = 0.60         # avg forecast confidence below this = uncertain
EXPEDITE_MAX_WEEKS = 2        # an expedite can pull a PO in by at most 2 weeks
EXPEDITE_COST_PCT = 0.15      # +15% of unit cost per unit expedited
TRANSFER_COST_PCT = 0.05      # 5% of unit cost per unit transferred
TRANSFER_TRANSIT_WEEKS = 1
BACKORDER_PENALTY_PCT = 0.30  # cost of leaving demand unmet, per unit
MAX_PO_DELAY_WEEKS = 3
PULL_AHEAD_WEEKS = 4         # planned orders may arrive up to 4 weeks early if capacity is full

ALLOWED_UOMS = ("EA", "KG", "CASE", "PALLET")


# --- ISO-week helpers --------------------------------------------------------
# Weeks are handled internally as integers relative to 2026W01 = 1.
# 2025 has 52 ISO weeks, so 2025W52 = 0, 2025W51 = -1, ...
WEEKS_IN_2025 = 52


def week_label(idx: int) -> str:
    """Integer week index -> 'YYYYWww'."""
    if idx >= 1:
        return f"{PLAN_YEAR}W{idx:02d}"
    return f"{PLAN_YEAR - 1}W{WEEKS_IN_2025 + idx:02d}"


def week_index(label: str) -> int:
    """'YYYYWww' -> integer week index (2026W01 = 1)."""
    year, wk = int(label[:4]), int(label[5:])
    if year == PLAN_YEAR:
        return wk
    if year == PLAN_YEAR - 1:
        return wk - WEEKS_IN_2025
    raise ValueError(f"week out of supported range: {label}")
