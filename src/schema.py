"""Data dictionary: the single source of truth for every table.

The generator writes these columns, the validator checks against them, and
`python -m src.docs` renders docs/data_dictionary.md and docs/schema.sql.

Field tuple: (name, type, required, allowed/range, unit, unique, rule)
"""
from __future__ import annotations

WEEK_RE = r"^20(25|26)W\d{2}$"
YN = ("Y", "N")
CATEGORIES = ("FERTILISER", "SEEDS", "PESTICIDE", "IRRIGATION", "TOOLS", "FEED")
REGIONS = ("NORTH", "SOUTH", "EAST", "WEST")
PO_STATUSES = ("PLACED", "CONFIRMED", "SHIPPED", "RECEIVED", "CANCELLED")
PO_EVENT_TYPES = ("PLACED", "CONFIRMED", "DELAYED", "SHIPPED", "RECEIVED", "CANCELLED")
ISSUE_TYPES = ("INBOUND_DOUBLE_COUNTED", "SUBSTITUTE_NOT_APPROVED",
               "SUPPLIER_CAPACITY_EXCEEDED", "LEAD_TIME_IGNORED", "UOM_MISMATCH")
CAUSE_CODES = ("DEMAND_SPIKE", "SUPPLY_DELAY", "SUPPLIER_CONSTRAINED",
               "PRODUCTION_CONSTRAINED", "INSIDE_LEAD_TIME", "FORECAST_UNCERTAIN",
               "DATA_ISSUE", "LOW_COVERAGE")
MITIGATION_TYPES = ("EXPEDITE_PO", "ALT_SUPPLIER", "TRANSFER", "SUBSTITUTE",
                    "INCREASE_PRODUCTION", "ACCEPT_BACKORDER")

F = tuple  # readability alias

TABLES: dict[str, dict] = {
    # ------------------------------------------------------------ masters
    "sku": {
        "kind": "master", "pk": ["sku_id"], "fks": {},
        "desc": "One row per product (stock keeping unit).",
        "fields": [
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", True, "immutable, zero-padded")),
            F(("sku_name", "str", True, None, "", False, "non-empty")),
            F(("category", "str", True, CATEGORIES, "", False, "enum")),
            F(("base_uom", "str", True, ("EA", "KG"), "", False, "all planning math uses this unit")),
            F(("case_size", "int", True, (1, 500), "base units per CASE", False, "> 0")),
            F(("unit_cost", "float", True, (0.01, 1e6), "INR per base unit", False, "> 0")),
            F(("criticality", "str", True, ("A", "B", "C"), "", False, "A = most critical")),
            F(("is_manufactured", "str", True, YN, "", False, "Y = produced from a BOM")),
        ],
    },
    "location": {
        "kind": "master", "pk": ["location_id"], "fks": {},
        "desc": "One row per plant, distribution centre or store.",
        "fields": [
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", True, "immutable")),
            F(("location_name", "str", True, None, "", False, "")),
            F(("location_type", "str", True, ("PLANT", "DC", "STORE"), "", False, "enum")),
            F(("region", "str", True, REGIONS, "", False, "enum")),
        ],
    },
    "supplier": {
        "kind": "master", "pk": ["supplier_id"], "fks": {},
        "desc": "One row per vendor.",
        "fields": [
            F(("supplier_id", "str", True, r"^SUP-\d{4}$", "", True, "immutable")),
            F(("supplier_name", "str", True, None, "", False, "")),
            F(("region", "str", True, REGIONS, "", False, "enum")),
            F(("reliability_score", "float", True, (0.0, 1.0), "probability", False, "lower = more delays")),
        ],
    },
    # ------------------------------------------------------------ bridges / reference
    "uom_conversion": {
        "kind": "reference", "pk": ["sku_id", "from_uom"], "fks": {"sku_id": "sku.sku_id"},
        "desc": "Conversion factors to the SKU's base unit. A UoM with no row here cannot be planned.",
        "fields": [
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku")),
            F(("from_uom", "str", True, ("EA", "KG", "CASE"), "", False, "")),
            F(("to_uom", "str", True, ("EA", "KG"), "", False, "= sku.base_uom")),
            F(("factor", "float", True, (0.0001, 1e6), "base units per from_uom", False, "> 0")),
        ],
    },
    "sku_location": {
        "kind": "bridge", "pk": ["sku_id", "location_id"],
        "fks": {"sku_id": "sku.sku_id", "location_id": "location.location_id",
                "primary_supplier_id": "supplier.supplier_id"},
        "desc": "Assortment (N:M SKU-Location): which SKUs each location stocks and plans.",
        "fields": [
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku")),
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", False, "FK location")),
            F(("primary_supplier_id", "str", False, r"^SUP-\d{4}$", "", False,
               "FK supplier; empty for manufactured SKUs")),
        ],
    },
    "supplier_sku": {
        "kind": "bridge", "pk": ["supplier_id", "sku_id"],
        "fks": {"supplier_id": "supplier.supplier_id", "sku_id": "sku.sku_id"},
        "desc": "N:M Supplier-SKU: who can supply what, at what MOQ and price.",
        "fields": [
            F(("supplier_id", "str", True, r"^SUP-\d{4}$", "", False, "FK supplier")),
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku")),
            F(("is_primary", "str", True, YN, "", False, "exactly one Y per SKU")),
            F(("moq", "int", True, (1, 1e7), "base units", False, "> 0")),
            F(("unit_price", "float", True, (0.01, 1e6), "INR per base unit", False, "> 0")),
            F(("effective_from", "str", True, WEEK_RE, "ISO week", False, "<= effective_to")),
            F(("effective_to", "str", True, WEEK_RE, "ISO week", False, "")),
        ],
    },
    "supplier_capacity": {
        "kind": "child", "pk": ["capacity_id"],
        "fks": {"supplier_id": "supplier.supplier_id", "sku_id": "sku.sku_id",
                ("supplier_id", "sku_id"): "supplier_sku"},
        "desc": "Max units a supplier can deliver of a SKU in a week (all locations combined).",
        "unique": [["supplier_id", "sku_id", "week"]],
        "fields": [
            F(("capacity_id", "str", True, r"^CAP-\d{7}$", "", True, "")),
            F(("supplier_id", "str", True, r"^SUP-\d{4}$", "", False, "FK supplier")),
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku")),
            F(("week", "str", True, WEEK_RE, "ISO week", False, "")),
            F(("capacity_qty", "int", True, (0, 1e9), "base units / week", False, ">= 0")),
        ],
    },
    "lead_time": {
        "kind": "child", "pk": ["lead_time_id"],
        "fks": {"supplier_id": "supplier.supplier_id", "sku_id": "sku.sku_id",
                "location_id": "location.location_id"},
        "desc": "Weeks from placing a PO to arrival, per supplier, SKU and destination.",
        "unique": [["supplier_id", "sku_id", "location_id"]],
        "fields": [
            F(("lead_time_id", "str", True, r"^LT-\d{6}$", "", True, "")),
            F(("supplier_id", "str", True, r"^SUP-\d{4}$", "", False, "FK supplier")),
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku")),
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", False, "FK location")),
            F(("lead_time_weeks", "int", True, (1, 12), "weeks", False, "")),
            F(("effective_from", "str", True, WEEK_RE, "ISO week", False, "<= effective_to")),
            F(("effective_to", "str", True, WEEK_RE, "ISO week", False, "")),
        ],
    },
    "sku_substitute": {
        "kind": "bridge", "pk": ["sku_id", "substitute_sku_id"],
        "fks": {"sku_id": "sku.sku_id", "substitute_sku_id": "sku.sku_id"},
        "desc": "N:M SKU-SKU: which SKU may replace another. Only approved = Y may be used.",
        "fields": [
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku (the short one)")),
            F(("substitute_sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku, != sku_id")),
            F(("ratio", "float", True, (0.1, 10), "substitute units per original unit", False, "> 0")),
            F(("approved", "str", True, YN, "", False, "")),
            F(("effective_from", "str", True, WEEK_RE, "ISO week", False, "")),
        ],
    },
    "bom": {
        "kind": "bridge", "pk": ["parent_sku_id", "component_sku_id"],
        "fks": {"parent_sku_id": "sku.sku_id", "component_sku_id": "sku.sku_id"},
        "desc": "Bill of materials: components consumed per unit of a manufactured SKU.",
        "fields": [
            F(("parent_sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku, is_manufactured = Y")),
            F(("component_sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku, purchased")),
            F(("qty_per", "float", True, (0.001, 1000), "component base units per parent unit", False, "> 0")),
        ],
    },
    # ------------------------------------------------------------ transactions
    "forecast_demand": {
        "kind": "transaction", "pk": ["demand_id"],
        "fks": {"sku_id": "sku.sku_id", "location_id": "location.location_id",
                ("sku_id", "location_id"): "sku_location"},
        "desc": "Forecast demand per SKU-location per week (input, not predicted by us).",
        "unique": [["sku_id", "location_id", "week"]],
        "fields": [
            F(("demand_id", "str", True, r"^DEM-SKU-\d{6}-LOC-\d{3}-2026W\d{2}$", "", True,
               "= DEM-<sku>-<location>-<week>")),
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku")),
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", False, "FK location")),
            F(("week", "str", True, WEEK_RE, "ISO week", False, "2026W01..2026W52")),
            F(("qty", "int", True, (0, 1e9), "uom", False, ">= 0")),
            F(("uom", "str", True, ("EA", "KG", "CASE", "PALLET"), "", False, "must have a conversion")),
            F(("confidence", "float", True, (0.0, 1.0), "probability", False, "")),
        ],
    },
    "inventory": {
        "kind": "transaction", "pk": ["inventory_id"],
        "fks": {"sku_id": "sku.sku_id", "location_id": "location.location_id",
                ("sku_id", "location_id"): "sku_location"},
        "desc": "On-hand stock snapshot at the start of the planning week.",
        "unique": [["sku_id", "location_id", "as_of_week"]],
        "fields": [
            F(("inventory_id", "str", True, r"^INV-\d{6}$", "", True, "")),
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku")),
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", False, "FK location")),
            F(("as_of_week", "str", True, WEEK_RE, "ISO week", False, "= 2026W01")),
            F(("on_hand_qty", "int", True, (0, 1e9), "uom", False, ">= 0")),
            F(("uom", "str", True, ("EA", "KG", "CASE"), "", False, "")),
        ],
    },
    "purchase_order": {
        "kind": "transaction", "pk": ["po_id"],
        "fks": {"supplier_id": "supplier.supplier_id", "sku_id": "sku.sku_id",
                "location_id": "location.location_id",
                ("supplier_id", "sku_id"): "supplier_sku",
                ("sku_id", "location_id"): "sku_location"},
        "desc": "Inbound orders to suppliers. status and expected_arrival_week are derived from events.",
        "fields": [
            F(("po_id", "str", True, r"^PO-2026-\d{6}$", "", True, "immutable")),
            F(("supplier_ref", "str", True, None, "", False, "supplier confirmation no.; unique per real order")),
            F(("supplier_id", "str", True, r"^SUP-\d{4}$", "", False, "FK supplier")),
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku")),
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", False, "FK location (destination)")),
            F(("order_week", "str", True, WEEK_RE, "ISO week", False, "<= as-of week")),
            F(("promised_arrival_week", "str", True, WEEK_RE, "ISO week", False,
               "= order_week + lead_time_weeks")),
            F(("expected_arrival_week", "str", True, WEEK_RE, "ISO week", False,
               "derived: promised + sum(event delays)")),
            F(("qty", "int", True, (1, 1e9), "uom", False, "> 0")),
            F(("uom", "str", True, ("EA", "KG", "CASE", "PALLET"), "", False, "must have a conversion")),
            F(("status", "str", True, PO_STATUSES, "", False, "derived: last event to_status")),
        ],
    },
    "purchase_order_event": {
        "kind": "event", "pk": ["event_id"],
        "fks": {"po_id": "purchase_order.po_id"},
        "desc": "Append-only PO lifecycle history. Never updated in place.",
        "unique": [["po_id", "event_seq"]],
        "fields": [
            F(("event_id", "str", True, r"^POE-\d{7}$", "", True, "")),
            F(("po_id", "str", True, r"^PO-2026-\d{6}$", "", False, "FK purchase_order")),
            F(("event_seq", "int", True, (1, 100), "", False, "1..n per PO, no gaps")),
            F(("event_week", "str", True, WEEK_RE, "ISO week", False, "non-decreasing, <= as-of")),
            F(("event_type", "str", True, PO_EVENT_TYPES, "", False, "")),
            F(("from_status", "str", False, PO_STATUSES, "", False, "empty for first event")),
            F(("to_status", "str", True, PO_STATUSES, "", False, "allowed transition")),
            F(("delay_weeks", "int", True, (0, 12), "weeks", False, "> 0 only for DELAYED")),
            F(("reason", "str", False, None, "", False, "")),
        ],
    },
    "production_plan": {
        "kind": "transaction", "pk": ["production_id"],
        "fks": {"sku_id": "sku.sku_id", "location_id": "location.location_id",
                ("sku_id", "location_id"): "sku_location"},
        "desc": "Planned weekly output of manufactured SKUs at plants, with plant capacity.",
        "unique": [["sku_id", "location_id", "week"]],
        "fields": [
            F(("production_id", "str", True, r"^PP-2026-\d{6}$", "", True, "")),
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "FK sku, is_manufactured = Y")),
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", False, "FK location, type PLANT")),
            F(("week", "str", True, WEEK_RE, "ISO week", False, "")),
            F(("planned_qty", "int", True, (0, 1e9), "base units", False, ">= 0")),
            F(("capacity_qty", "int", True, (0, 1e9), "base units", False, ">= 0")),
        ],
    },
    # ------------------------------------------------------------ engine outputs
    "issue_log": {
        "kind": "output", "pk": ["issue_id"], "fks": {},
        "desc": "Data problems the engine detected on its own, and what it did about them.",
        "fields": [
            F(("issue_id", "str", True, r"^ISS-\d{6}$", "", True, "")),
            F(("issue_type", "str", True, ISSUE_TYPES, "", False, "")),
            F(("entity", "str", True, None, "", False, "table of record_id")),
            F(("record_id", "str", True, None, "", False, "offending record")),
            F(("related_ids", "str", False, None, "", False, "';'-separated")),
            F(("action_taken", "str", True, None, "", False, "")),
        ],
    },
    "firm_receipt": {
        "kind": "output", "pk": ["po_id", "receipt_week"],
        "fks": {"po_id": "purchase_order.po_id", ("sku_id", "location_id"): "sku_location"},
        "desc": "Each counted PO (split if capacity deferred part of it), cleaned and converted: "
                "the evidence behind pab.firm_receipts.",
        "fields": [
            F(("po_id", "str", True, r"^PO-2026-\d{6}$", "", False, "FK purchase_order")),
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "")),
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", False, "")),
            F(("receipt_week", "str", True, WEEK_RE, "ISO week", False, "after lead-time/capacity fixes and delays")),
            F(("qty_base", "float", True, (0, 1e12), "base units", False, "")),
            F(("adjustment", "str", False, None, "", False, "what the engine changed, if anything")),
        ],
    },
    "dependent_demand": {
        "kind": "output", "pk": ["production_id", "component_sku_id"],
        "fks": {"production_id": "production_plan.production_id", "component_sku_id": "sku.sku_id"},
        "desc": "BOM explosion: component demand created by each production run.",
        "fields": [
            F(("production_id", "str", True, r"^PP-2026-\d{6}$", "", False, "")),
            F(("component_sku_id", "str", True, r"^SKU-\d{6}$", "", False, "")),
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", False, "")),
            F(("week", "str", True, WEEK_RE, "ISO week", False, "")),
            F(("qty_base", "float", True, (0, 1e12), "base units", False, "= produced x qty_per")),
        ],
    },
    "planned_order": {
        "kind": "output", "pk": ["planned_order_id"],
        "fks": {"supplier_id": "supplier.supplier_id", ("sku_id", "location_id"): "sku_location"},
        "desc": "Orders the engine proposes beyond the lead-time fence to keep PAB >= 0.",
        "fields": [
            F(("planned_order_id", "str", True, r"^PLN-2026-\d{6}$", "", True, "")),
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "")),
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", False, "")),
            F(("supplier_id", "str", True, r"^SUP-\d{4}$", "", False, "primary supplier")),
            F(("order_week", "str", True, WEEK_RE, "ISO week", False, "= arrival - lead time, >= as-of")),
            F(("arrival_week", "str", True, WEEK_RE, "ISO week", False, "")),
            F(("required_qty", "float", True, (0, 1e12), "base units", False, "gap to cover")),
            F(("qty", "float", True, (0, 1e12), "base units", False, ">= moq unless 0; <= spare capacity")),
            F(("capped_by_capacity", "str", True, YN, "", False, "")),
        ],
    },
    "pab": {
        "kind": "output", "pk": ["sku_id", "location_id", "week"],
        "fks": {("sku_id", "location_id"): "sku_location"},
        "desc": "Projected available balance: one 'bank statement' line per SKU-location-week.",
        "fields": [
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "")),
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", False, "")),
            F(("week", "str", True, WEEK_RE, "ISO week", False, "")),
            F(("in_firm_zone", "str", True, YN, "", False, "Y = inside lead-time fence")),
            F(("opening", "float", True, None, "base units", False, "week 1 = on-hand; else prior closing")),
            F(("firm_receipts", "float", True, (0, 1e12), "base units", False, "= sum firm_receipt")),
            F(("production_receipts", "float", True, (0, 1e12), "base units", False, "min(planned, capacity)")),
            F(("planned_receipts", "float", True, (0, 1e12), "base units", False, "= sum planned_order")),
            F(("independent_demand", "float", True, (0, 1e12), "base units", False, "forecast, converted")),
            F(("dependent_demand", "float", True, (0, 1e12), "base units", False, "= sum dependent_demand")),
            F(("closing", "float", True, None, "base units", False,
               "opening + receipts + production + planned - demand; negative = backorder")),
        ],
    },
    "shortage": {
        "kind": "output", "pk": ["shortage_id"],
        "fks": {"demand_id": "forecast_demand.demand_id", ("sku_id", "location_id"): "sku_location"},
        "desc": "One row per unbroken run of weeks with closing < 0.",
        "fields": [
            F(("shortage_id", "str", True, r"^SHORT-2026-\d{6}$", "", True, "")),
            F(("sku_id", "str", True, r"^SKU-\d{6}$", "", False, "")),
            F(("location_id", "str", True, r"^LOC-\d{3}$", "", False, "")),
            F(("demand_id", "str", True, r"^DEM-", "", False, "demand row of the first short week")),
            F(("start_week", "str", True, WEEK_RE, "ISO week", False, "<= end_week")),
            F(("end_week", "str", True, WEEK_RE, "ISO week", False, "")),
            F(("duration_weeks", "int", True, (1, 52), "weeks", False, "")),
            F(("peak_deficit", "float", True, (0, 1e12), "base units", False, "= -min(closing) in run")),
            F(("shortfall_value", "float", True, (0, 1e15), "INR", False, "peak_deficit x unit_cost")),
            F(("in_firm_zone", "str", True, YN, "", False, "starts inside lead-time fence")),
            F(("priority_score", "float", True, (0, 1e15), "", False, "see README")),
            F(("priority_rank", "int", True, (1, 1e9), "", True, "1 = fix first")),
            F(("status", "str", True, ("OPEN",), "", False, "")),
        ],
    },
    "shortage_cause": {
        "kind": "output", "pk": ["shortage_id", "cause_code", "evidence_id"],
        "fks": {"shortage_id": "shortage.shortage_id"},
        "desc": "Why each shortage happened, with a pointer to the evidence row.",
        "fields": [
            F(("shortage_id", "str", True, r"^SHORT-2026-\d{6}$", "", False, "")),
            F(("cause_code", "str", True, CAUSE_CODES, "", False, "")),
            F(("evidence_entity", "str", True, None, "", False, "table of evidence_id")),
            F(("evidence_id", "str", True, None, "", False, "row that proves the cause")),
            F(("detail", "str", True, None, "", False, "")),
        ],
    },
    "mitigation_option": {
        "kind": "output", "pk": ["mitigation_id"],
        "fks": {"shortage_id": "shortage.shortage_id"},
        "desc": "Candidate fixes per shortage with cost and service trade-offs. Infeasible ones are kept with a reason.",
        "fields": [
            F(("mitigation_id", "str", True, r"^MIT-SHORT-2026-\d{6}-\d{2}$", "", True, "MIT-<shortage>-NN")),
            F(("shortage_id", "str", True, r"^SHORT-2026-\d{6}$", "", False, "")),
            F(("mitigation_type", "str", True, MITIGATION_TYPES, "", False, "")),
            F(("source_ref", "str", False, None, "", False, "po_id / supplier_id / location_id / sku_id")),
            F(("qty", "float", True, (0, 1e12), "base units", False, "")),
            F(("arrival_week", "str", False, WEEK_RE, "ISO week", False, "")),
            F(("total_cost", "float", True, (0, 1e15), "INR", False, "")),
            F(("units_covered", "float", True, (0, 1e12), "base units", False, "<= peak_deficit")),
            F(("fill_rate", "float", True, (0, 1), "share", False, "units_covered / peak_deficit")),
            F(("cost_per_unit_covered", "float", False, (0, 1e12), "INR", False, "")),
            F(("weeks_recovered", "int", True, (0, 52), "weeks", False, "short weeks this option fixes")),
            F(("feasible", "str", True, YN, "", False, "")),
            F(("rejection_reason", "str", False, None, "", False, "set when feasible = N")),
            F(("recommended", "str", True, YN, "", False, "at most one Y per shortage")),
        ],
    },
}

INPUT_TABLES = [t for t, s in TABLES.items() if s["kind"] != "output"]
OUTPUT_TABLES = [t for t, s in TABLES.items() if s["kind"] == "output"]


def columns(table: str) -> list[str]:
    return [f[0] for f in TABLES[table]["fields"]]
