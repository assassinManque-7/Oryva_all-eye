# Demand, Inventory & Supply Planning — Oryva AI student assignment

A reproducible, auditable planning pipeline that **matches forecast demand to inventory, supplier capacity, lead times and production constraints, then identifies, explains and prioritises shortages and proposes mitigations**.

It consists of four parts:

1. **Seeded synthetic data generator**: 15 input tables, labelled edge cases, and a separate ground-truth file.
2. **Planning engine**: computes the week-by-week projected available balance (PAB), applies a lead-time fence, plans orders, detects shortages, attaches evidence-backed causes, ranks shortages and proposes mitigations with cost and service trade-offs.
3. **Validation suite**: 479 checks covering keys, joins, enums, dates, lifecycles, arithmetic reconciliation, policy compliance, anomaly labelling and leakage.
4. **Evaluation**: detection precision and recall against ground truth, plus planning metrics.

No external data is used. Everything is synthetic (see [Provenance](#provenance)).

---

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Python 3.11+ (tested on 3.13)
pip install -r requirements.txt

bash scripts/run_all.sh starter      # ~5 s: generate -> plan -> validate -> evaluate -> export
bash scripts/run_all.sh full         # ~4 min: 3,000 SKUs x 50 locations x 52 weeks
pytest -q                            # 18 tests incl. hand-worked PAB cases and mutation tests
bash scripts/reproduce.sh starter    # generate twice, compare SHA-256 of every file
```

Individual steps:

```bash
python -m src.generate --seed 20261022 --scale starter --out data/starter   # or --scale full
python -m src.plan     --data data/starter
python -m src.validate --data data/starter     # exit code 1 if any check fails
python -m src.evaluate --data data/starter
python -m src.export   --data data/starter     # SQL seed + JSON
python -m src.docs                             # regenerate docs/data_dictionary.md + docs/schema.sql
```

| Scale | SKUs | Locations | Suppliers | Inbound POs | Weeks | Edge cases / type |
|---|---|---|---|---|---|---|
| `starter` | 60 | 6 | 15 | 250 | 52 | 4 |
| `full` | 3,000 | 50 | 500 | 10,000 (+40 injected) | 52 | 20 |

Both scales use the same generator code. Only the parameters in `src/config.py` differ. The full scale writes gzipped CSVs.

## Repository layout

```
src/
  config.py      scale presets, planning constants, ISO-week helpers
  schema.py      data dictionary: single source of truth for every table
  generate.py    seeded generator + edge-case injection + ground truth
  plan.py        planning engine (never reads ground truth)
  validate.py    479 integrity / reconciliation / policy checks
  evaluate.py    detection precision/recall + planning metrics
  export.py      SQLite seed (FK-enforced) + JSON
  docs.py        renders docs/ from schema.py
tests/           pytest: hand-worked PAB cases, end-to-end, reproducibility, mutation tests
scripts/         run_all.sh, reproduce.sh
docs/            data_dictionary.md, schema.sql
data/<scale>/
  input/         generated source tables (what the engine reads)
  ground_truth/  ground_truth.csv (answer key; engine never reads it)
  output/        engine results: pab, shortage, shortage_cause, mitigation_option, ...
  reports/       plan_summary.json, validation_summary.json, evaluation.json, reproducibility.txt
  export/        seed.sql, seed.json (starter only)
  manifest.json  seed, command, version, row count + SHA-256 of every file
```

---

## Data model

The full field-level dictionary (type, required, allowed values, unit, uniqueness, rule) is in [`docs/data_dictionary.md`](docs/data_dictionary.md), and the DDL is in [`docs/schema.sql`](docs/schema.sql). Both are generated from `src/schema.py`, which also drives the validator, so documentation and checks cannot drift apart.

```mermaid
erDiagram
  SKU ||--o{ SKU_LOCATION : "stocked at"
  LOCATION ||--o{ SKU_LOCATION : stocks
  SUPPLIER ||--o{ SUPPLIER_SKU : offers
  SKU ||--o{ SUPPLIER_SKU : "offered by"
  SUPPLIER_SKU ||--o{ SUPPLIER_CAPACITY : "weekly capacity"
  SUPPLIER_SKU ||--o{ LEAD_TIME : "per destination"
  SKU ||--o{ SKU_SUBSTITUTE : "may be replaced by"
  SKU ||--o{ BOM : "made from"
  SKU ||--o{ UOM_CONVERSION : "unit factors"
  SKU_LOCATION ||--o{ FORECAST_DEMAND : "52 weeks"
  SKU_LOCATION ||--|| INVENTORY : "on-hand at 2026W01"
  SUPPLIER_SKU ||--o{ PURCHASE_ORDER : "ordered via"
  PURCHASE_ORDER ||--o{ PURCHASE_ORDER_EVENT : "append-only history"
  SKU_LOCATION ||--o{ PRODUCTION_PLAN : "plants only"
  SKU_LOCATION ||--o{ PAB : "52 weekly rows"
  SKU_LOCATION ||--o{ SHORTAGE : "negative runs"
  SHORTAGE ||--o{ SHORTAGE_CAUSE : "explained by"
  SHORTAGE ||--o{ MITIGATION_OPTION : "fixed by"
```

| Kind | Tables |
|---|---|
| Master | `sku`, `location`, `supplier` |
| Bridge (N:M) | `sku_location` (assortment), `supplier_sku` (MOQ, price, primary flag), `sku_substitute` (approved flag, ratio), `bom` |
| Reference / child | `uom_conversion`, `supplier_capacity` (per supplier-SKU-week), `lead_time` (per supplier-SKU-destination, effective dates) |
| Transaction | `forecast_demand`, `inventory`, `purchase_order`, `production_plan` |
| Event (append-only) | `purchase_order_event`. PO `status` and `expected_arrival_week` are **derived** by replaying events, never overwritten |
| Output | `issue_log`, `firm_receipt`, `dependent_demand`, `planned_order`, `pab`, `shortage`, `shortage_cause`, `mitigation_option` |

**IDs** follow the brief and never change: `SKU-000001`, `DEM-SKU-000001-LOC-001-2026W01`, `PO-2026-000001`, `SHORT-2026-000001`, `MIT-SHORT-2026-000001-01`. Other entities use the same style: `LOC-001`, `SUP-0001`, `CAP-0000001`, `LT-000001`, `POE-0000001`, `PP-2026-000001`, `PLN-2026-000001`, `ISS-000001`.

**Lifecycle (PO):** PLACED → CONFIRMED → SHIPPED → RECEIVED, with CANCELLED possible from PLACED or CONFIRMED. A DELAYED event keeps the status and adds `delay_weeks`. Events are only recorded up to the as-of week.

---

## Planning logic

The plan is made at the start of **2026W01** for 52 weeks. All quantities are converted to the SKU's base unit.

**1. Clean inbound supply** (`firm_receipt`, `issue_log`). Received and cancelled POs are not inbound: received stock is already in on-hand. Then, in this order:

1. **Duplicates.** A repeated `supplier_ref` is the same real order. Count it once.
2. **Units of measure.** A unit with no conversion is excluded and flagged.
3. **Lead time.** A promised arrival earlier than `order_week + lead_time` is moved to the earliest feasible week and flagged.
4. **Supplier capacity.** POs promised above weekly supplier capacity have the overflow deferred (and split if needed) to the next week, and are flagged.

After these steps, event delays are applied.

**2. Demand and production.** Independent demand is the forecast (converted). Manufactured SKUs receive `min(planned_qty, plant capacity)`. A BOM explosion turns each production run into **dependent demand** for its components at the plant.

**3. PAB, the week-by-week "bank statement"** for every SKU-location:

```
closing(w) = opening(w) + firm_receipts(w) + production_receipts(w) + planned_receipts(w)
             - independent_demand(w) - dependent_demand(w)
opening(1) = on-hand;   opening(w) = closing(w-1)
```

**4. Lead-time fence.** For weeks **before `1 + lead_time`** (the firm zone), only confirmed supply counts. No new order can arrive that soon. Beyond the fence, the engine plans orders from the primary supplier whenever the balance would go negative:

- quantity is `max(gap, MOQ)`, rounded up to the case size;
- it is limited by the supplier's remaining weekly capacity (shared across locations, with A-criticality SKUs planned first);
- if the week is full, the order may arrive up to 4 weeks early to use spare capacity;
- if capacity is below MOQ, no order is possible and the order is recorded as `capped_by_capacity = Y`.

**5. Backorder rule.** Unmet demand carries forward as a negative balance, so the arithmetic always reconciles.

Without the fence and planned orders, every SKU would look short a few weeks out, simply because nobody has placed those orders yet. With them, **every shortage is one that normal ordering cannot fix**.

## Shortages, causes and priority

A **shortage** is one unbroken run of weeks with `closing < 0`, recorded with start and end week, peak deficit, and the `demand_id` of the first short week.

Each cause is a documented rule with a pointer to the row that proves it (`shortage_cause.evidence_id`):

| Cause | Rule | Evidence |
|---|---|---|
| `INSIDE_LEAD_TIME` | starts before the earliest possible new arrival | `lead_time_id` |
| `DEMAND_SPIKE` | a week's demand > 1.5 × trailing 8-week average | `demand_id` |
| `SUPPLY_DELAY` | a PO promised on time was delayed past the shortage start | `event_id` of the DELAYED event |
| `SUPPLIER_CONSTRAINED` | a planned order was capped by capacity, or a firm PO was deferred by capacity | `planned_order_id` / `capacity_id` |
| `PRODUCTION_CONSTRAINED` | planned production > plant capacity | `production_id` |
| `FORECAST_UNCERTAIN` | average forecast confidence < 0.60 in the shortage window | `demand_id` |
| `DATA_ISSUE` | supply for this SKU-location was excluded or adjusted by a data check | `issue_id` |
| `LOW_COVERAGE` | fallback: stock plus supply simply below demand | `inventory_id` |

**Priority score** = criticality weight (A = 3, B = 2, C = 1) × shortfall value (peak deficit × unit cost, INR) ÷ start week. Bigger, more valuable and sooner shortages rank first (`priority_rank` 1 = fix first).

## Mitigations

Each shortage gets every applicable option. **Infeasible options are kept**, with a `rejection_reason`, so the reviewer can see what was considered.

| Option | Constraints enforced | Cost | Service |
|---|---|---|---|
| `EXPEDITE_PO` | an open PO landing after the start; pull in ≤ 2 weeks, not before week 2 | +15% of unit cost × qty | weeks recovered |
| `ALT_SUPPLIER` | non-primary approved supplier; MOQ, case size; arrives at `1 + its lead time`; must arrive before shortage ends; spare capacity that week | qty × that supplier's price | weeks recovered, units covered |
| `TRANSFER` | donor location's PAB stays ≥ 0 for every week after shipping; 1-week transit | 5% of unit cost × qty | units covered |
| `SUBSTITUTE` | **only if `approved = Y`**; substitute's own PAB stays ≥ 0; conversion ratio | price difference × qty | units covered |
| `INCREASE_PRODUCTION` | spare plant capacity before or during the shortage; BOM components available | unit cost × qty | units covered |
| `ACCEPT_BACKORDER` | always available baseline | 30% of unit cost × deficit (lost margin) | nothing recovered |

Every option reports `qty`, `total_cost`, `units_covered`, `fill_rate`, `cost_per_unit_covered` and `weeks_recovered`. **Recommended option:** the feasible one with the highest fill rate, then the lowest cost per unit covered. If no option covers anything, the recommendation is to accept the backorder.

---

## Edge cases (Section 6 of the brief)

A valid baseline is generated first, then the edge cases are injected on top of it. Only the rows named below are touched. Every case is written to `ground_truth/ground_truth.csv` with `issue_type`, `record_id`, `related_ids` and `expected_decision`.

| Brief wording | `issue_type` | Injection | Engine detection → decision |
|---|---|---|---|
| Inbound inventory counted twice | `INBOUND_DOUBLE_COUNTED` | copy of an open PO under a new `po_id`, same `supplier_ref` (events copied too) | repeated `supplier_ref` → counted once |
| Substitute SKU not approved | `SUBSTITUTE_NOT_APPROVED` | new `sku_substitute` row with `approved = N` | logged and blocked; any substitute option for it is infeasible (`UNAPPROVED_SUBSTITUTE`) |
| Supplier capacity exceeded | `SUPPLIER_CAPACITY_EXCEEDED` | extra PO pushing a supplier-SKU-week above `supplier_capacity` | load vs capacity → overflow deferred, flagged on the `capacity_id` |
| Shortage calculated without lead time | `LEAD_TIME_IGNORED` | PO promised arrival set earlier than `order_week + lead_time` (a naive plan would count it too early and hide a shortage) | recompute earliest arrival → receipt moved, flagged |
| Units-of-measure mismatch | `UOM_MISMATCH` | forecast or PO rows in `PALLET`, a unit with no conversion for that SKU | conversion lookup fails → row excluded, flagged |

## Validation and acceptance criteria

`python -m src.validate` writes `reports/validation_summary.json`. Every check counts the rows that break a rule, and 0 means pass. **Both scales pass all 479 checks.**

| Category | Examples |
|---|---|
| Primary keys / duplicates | PK and natural-key uniqueness on every table; no fully duplicated rows |
| Foreign keys | every single and composite FK across 23 tables, including shortage-cause evidence pointers |
| Enums / formats / ranges / types | from the data dictionary; ID regexes; `demand_id` composition |
| Dates | order < promised ≤ expected; effective_from ≤ effective_to; no event after as-of; planned orders not in the past |
| Lifecycle | event_seq 1..n, first event PLACED, only allowed transitions, from_status = previous to_status |
| Reconciliation | **PAB closing = opening + receipts − demand, every row**; opening = previous closing; week-1 opening = inventory; each PAB column = sum of its source rows (forecast, `firm_receipt`, `planned_order`, `dependent_demand`, production); PO status and expected arrival = event replay; peak deficit, shortfall value, priority |
| Shortages | each is a maximal negative run; every negative week belongs to a shortage; **every shortage has ≥ 1 cause** |
| Mitigations / policy | feasible substitutes are approved; alt-supplier options respect MOQ, lead time, capacity and window; transfers keep donor PAB ≥ 0; one recommendation each; infeasible options carry a reason |
| Planned orders | 0 or ≥ MOQ; total per supplier-SKU-week ≤ capacity |
| Labelled anomalies | each anomaly type is re-detected independently in raw data; **every violation must be labelled in ground truth and every label must exist** |
| Leakage | engine source never references ground truth; no label columns in input tables |

The tests also include **mutation tests**: break one thing (PAB arithmetic, an orphan FK, an illegal transition, a missing cause, an unapproved substitute marked feasible, an unlabelled anomaly) and assert that the validator fails.

## Evaluation (`reports/evaluation.json`)

Full scale, seed 20261022:

| Metric | Value |
|---|---|
| Anomaly detection vs ground truth | **100/100 found, 0 false positives** (precision 1.0, recall 1.0, each of 5 types 20/20) |
| SKU-locations / PAB rows | 11,730 / 609,960 |
| SKU-locations with ≥ 1 shortage | 5,090 (43%) → 6,493 shortages, 3,996 inside the lead-time fence |
| Shortages explained | 100% (avg 6.8 evidence rows each) |
| Cause mix (shortages affected) | inside lead time 3,996 · supplier constrained 3,244 · demand spike 2,140 · supply delay 383 · production constrained 215 · forecast uncertain 65 · data issue 30 |
| Planned orders capped by supplier capacity | 11.4% of 282,568 |
| Mitigation options | 19,437, of which 73.5% feasible |
| Recommended mix | transfer 2,517 · alt supplier 1,826 · accept backorder 1,393 · expedite 738 · substitute 18 · production 1 |

Starter scale: 20/20 detected, 0 false positives, 98 shortages across 64 of 154 SKU-locations. Full numbers are in `data/<scale>/reports/evaluation.json`.

## Reproducibility

- One `numpy.random.default_rng(seed)` is passed through every generation step. Rows are sorted by primary key, floats are rounded, gzip is written with `mtime=0`, and no timestamps are written into data.
- `manifest.json` records seed, scale, generator version, exact command, and a row count and SHA-256 for every file.
- `scripts/reproduce.sh <scale>` generates and plans twice into temp folders and compares row counts and checksums. The result is in `data/<scale>/reports/reproducibility.txt` (**IDENTICAL**).
- A test asserts that the same seed gives byte-identical files and a different seed gives different ones. Library versions are pinned because float formatting can differ across pandas versions.

## Realism and variation

| Aspect | How it is generated |
|---|---|
| Assortment | Agri-input categories (fertiliser, seeds, pesticide, irrigation, tools, feed). Fertiliser and feed are planned in KG, everything else in EA, with case packs. |
| Network | ~10% plants, ~30% DCs, the rest stores, across 4 regions. Each bought SKU is stocked at 2–6 locations (the assortment keeps 3,000 × 50 × 52 to ~610k realistic rows rather than 7.8M). |
| Demand | log-normal levels by SKU and location type (DC 2×, store 0.6×), category seasonality, ±15% noise, ~4% demand spikes (1.8–3.5×), and forecast confidence that decays with horizon |
| Suppliers | 1–3 per SKU (one primary); reliability ~Beta(8, 1.6) drives delay probability; ~15% tight capacity; random 50% capacity dips; MOQ of 1–3 weeks of demand |
| Lead times | supplier base + extra for cross-region; 1–7 weeks |
| POs | 10,000 orders over the last 6 weeks with a realistic lifecycle mix (received, shipped, confirmed, placed, ~2% cancelled, ~24% delayed 1–3 weeks); ~35% ordered in CASE |
| Production | ~10% of SKUs are blends made at plants from 2–3 bought components; ~25% of them plant-constrained |
| Substitutes | ~6% of SKUs have an approved same-category substitute |
| Stock | ~80% hold lead time + 0.5–3 weeks of cover; ~20% start low |

The dataset is deliberately stressed so that every shortage type, cause and mitigation path is exercised: about 40–45% of SKU-locations see at least one shortage.

## Assumptions and limitations

- Forecasts are given inputs. This project plans against them; it does not predict demand. Forecast confidence is used only to flag uncertain shortages.
- Backorder (not lost sales) is assumed. Safety stock is 0, so a shortage means PAB < 0.
- Planned orders use the primary supplier only. Switching suppliers is surfaced as a mitigation, not done automatically.
- Supplier capacity is consumed by *promised* week. Delays shift receipts but not capacity usage.
- Mitigation options are evaluated independently. Two options for different shortages may compete for the same spare capacity or donor stock. A next step would be a greedy or LP allocation across shortages in priority order.
- Transfers use a flat 1-week transit and 5% cost. Expedite and backorder costs are flat percentages (all in `src/config.py`).

## Provenance

Fully synthetic. No external dataset was accessed, downloaded or redistributed. Category words and Indian city names are generic vocabulary used only to make records readable. No personal or confidential data is involved.

## Requirement traceability

| Brief section | Where |
|---|---|
| 3. Master data first, dependent records next | `generate.py` (generation order in module docstring) |
| 3. Preserve history | `purchase_order_event` (append-only); PO status and arrival derived by replay |
| 3. Derive outcomes from rules | all statuses, balances, shortages, causes, scores and options computed, never randomly assigned |
| 4. PKs, FKs, cardinality, bridges, effective dates, lifecycle | `docs/data_dictionary.md`, `docs/schema.sql`, ER diagram above |
| 4. ID conventions | regex-validated in `validate.py` |
| 5. Steps 1–10 | dictionary, ordered generation, deterministic IDs, scale parameters, injection, derivation, ground truth, validation, export (CSV + SQL + JSON + manifest), reproducibility |
| 6. Edge cases | table above; `ground_truth.csv`; 100% detected |
| 7. Acceptance criteria | Validation section; `reports/validation_summary.json` |
| 8. Evaluation areas A–G | A: realism table · B, C: FK/lifecycle checks · D: reconciliation · E: firm zone, capacity caps, infeasible paths, 5 anomaly types · F: separate ground truth plus leakage checks · G: seed, manifest, reproduce.sh, provenance |
| 10. Submission | this README, tests, data exports, reports |
