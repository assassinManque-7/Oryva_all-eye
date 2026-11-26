# Data dictionary

Generated from `src/schema.py` (the same definitions drive the generator and the validator).
All quantities in planning outputs are in the SKU's **base unit** (`sku.base_uom`). Weeks are ISO weeks `YYYYWww`; the plan is made at the start of 2026W01.

| Table | Kind | Primary key | Foreign keys |
|---|---|---|---|
| [`sku`](#sku) | master | `sku_id` | none |
| [`location`](#location) | master | `location_id` | none |
| [`supplier`](#supplier) | master | `supplier_id` | none |
| [`uom_conversion`](#uom_conversion) | reference | `sku_id+from_uom` | `sku_id` → `sku.sku_id` |
| [`sku_location`](#sku_location) | bridge | `sku_id+location_id` | `sku_id` → `sku.sku_id`; `location_id` → `location.location_id`; `primary_supplier_id` → `supplier.supplier_id` |
| [`supplier_sku`](#supplier_sku) | bridge | `supplier_id+sku_id` | `supplier_id` → `supplier.supplier_id`; `sku_id` → `sku.sku_id` |
| [`supplier_capacity`](#supplier_capacity) | child | `capacity_id` | `supplier_id` → `supplier.supplier_id`; `sku_id` → `sku.sku_id`; `supplier_id+sku_id` → `supplier_sku` |
| [`lead_time`](#lead_time) | child | `lead_time_id` | `supplier_id` → `supplier.supplier_id`; `sku_id` → `sku.sku_id`; `location_id` → `location.location_id` |
| [`sku_substitute`](#sku_substitute) | bridge | `sku_id+substitute_sku_id` | `sku_id` → `sku.sku_id`; `substitute_sku_id` → `sku.sku_id` |
| [`bom`](#bom) | bridge | `parent_sku_id+component_sku_id` | `parent_sku_id` → `sku.sku_id`; `component_sku_id` → `sku.sku_id` |
| [`forecast_demand`](#forecast_demand) | transaction | `demand_id` | `sku_id` → `sku.sku_id`; `location_id` → `location.location_id`; `sku_id+location_id` → `sku_location` |
| [`inventory`](#inventory) | transaction | `inventory_id` | `sku_id` → `sku.sku_id`; `location_id` → `location.location_id`; `sku_id+location_id` → `sku_location` |
| [`purchase_order`](#purchase_order) | transaction | `po_id` | `supplier_id` → `supplier.supplier_id`; `sku_id` → `sku.sku_id`; `location_id` → `location.location_id`; `supplier_id+sku_id` → `supplier_sku`; `sku_id+location_id` → `sku_location` |
| [`purchase_order_event`](#purchase_order_event) | event | `event_id` | `po_id` → `purchase_order.po_id` |
| [`production_plan`](#production_plan) | transaction | `production_id` | `sku_id` → `sku.sku_id`; `location_id` → `location.location_id`; `sku_id+location_id` → `sku_location` |
| [`issue_log`](#issue_log) | output | `issue_id` | none |
| [`firm_receipt`](#firm_receipt) | output | `po_id+receipt_week` | `po_id` → `purchase_order.po_id`; `sku_id+location_id` → `sku_location` |
| [`dependent_demand`](#dependent_demand) | output | `production_id+component_sku_id` | `production_id` → `production_plan.production_id`; `component_sku_id` → `sku.sku_id` |
| [`planned_order`](#planned_order) | output | `planned_order_id` | `supplier_id` → `supplier.supplier_id`; `sku_id+location_id` → `sku_location` |
| [`pab`](#pab) | output | `sku_id+location_id+week` | `sku_id+location_id` → `sku_location` |
| [`shortage`](#shortage) | output | `shortage_id` | `demand_id` → `forecast_demand.demand_id`; `sku_id+location_id` → `sku_location` |
| [`shortage_cause`](#shortage_cause) | output | `shortage_id+cause_code+evidence_id` | `shortage_id` → `shortage.shortage_id` |
| [`mitigation_option`](#mitigation_option) | output | `mitigation_id` | `shortage_id` → `shortage.shortage_id` |

**Kinds:** master = independent business objects; bridge = many-to-many pairing; reference/child = facts hanging off a parent; transaction = things planned or ordered at a time; event = append-only history; output = computed by the planning engine.

## sku

One row per product (stock keeping unit).

- **Kind:** master  
- **Primary key:** `sku_id`  
- **Foreign keys:** none  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  | yes | immutable, zero-padded |
| `sku_name` | str | yes |  |  |  | non-empty |
| `category` | str | yes | FERTILISER, SEEDS, PESTICIDE, IRRIGATION, TOOLS, FEED |  |  | enum |
| `base_uom` | str | yes | EA, KG |  |  | all planning math uses this unit |
| `case_size` | int | yes | 1 to 500 | base units per CASE |  | > 0 |
| `unit_cost` | float | yes | 0.01 to 1e+06 | INR per base unit |  | > 0 |
| `criticality` | str | yes | A, B, C |  |  | A = most critical |
| `is_manufactured` | str | yes | Y, N |  |  | Y = produced from a BOM |

## location

One row per plant, distribution centre or store.

- **Kind:** master  
- **Primary key:** `location_id`  
- **Foreign keys:** none  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  | yes | immutable |
| `location_name` | str | yes |  |  |  |  |
| `location_type` | str | yes | PLANT, DC, STORE |  |  | enum |
| `region` | str | yes | NORTH, SOUTH, EAST, WEST |  |  | enum |

## supplier

One row per vendor.

- **Kind:** master  
- **Primary key:** `supplier_id`  
- **Foreign keys:** none  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `supplier_id` | str | yes | regex `^SUP-\d{4}$` |  | yes | immutable |
| `supplier_name` | str | yes |  |  |  |  |
| `region` | str | yes | NORTH, SOUTH, EAST, WEST |  |  | enum |
| `reliability_score` | float | yes | 0 to 1 | probability |  | lower = more delays |

## uom_conversion

Conversion factors to the SKU's base unit. A UoM with no row here cannot be planned.

- **Kind:** reference  
- **Primary key:** `sku_id+from_uom`  
- **Foreign keys:** `sku_id` → `sku.sku_id`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku |
| `from_uom` | str | yes | EA, KG, CASE |  |  |  |
| `to_uom` | str | yes | EA, KG |  |  | = sku.base_uom |
| `factor` | float | yes | 0.0001 to 1e+06 | base units per from_uom |  | > 0 |

## sku_location

Assortment (N:M SKU-Location): which SKUs each location stocks and plans.

- **Kind:** bridge  
- **Primary key:** `sku_id+location_id`  
- **Foreign keys:** `sku_id` → `sku.sku_id`; `location_id` → `location.location_id`; `primary_supplier_id` → `supplier.supplier_id`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku |
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  |  | FK location |
| `primary_supplier_id` | str | no | regex `^SUP-\d{4}$` |  |  | FK supplier; empty for manufactured SKUs |

## supplier_sku

N:M Supplier-SKU: who can supply what, at what MOQ and price.

- **Kind:** bridge  
- **Primary key:** `supplier_id+sku_id`  
- **Foreign keys:** `supplier_id` → `supplier.supplier_id`; `sku_id` → `sku.sku_id`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `supplier_id` | str | yes | regex `^SUP-\d{4}$` |  |  | FK supplier |
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku |
| `is_primary` | str | yes | Y, N |  |  | exactly one Y per SKU |
| `moq` | int | yes | 1 to 1e+07 | base units |  | > 0 |
| `unit_price` | float | yes | 0.01 to 1e+06 | INR per base unit |  | > 0 |
| `effective_from` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  | <= effective_to |
| `effective_to` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  |  |

## supplier_capacity

Max units a supplier can deliver of a SKU in a week (all locations combined).

- **Kind:** child  
- **Primary key:** `capacity_id`  
- **Foreign keys:** `supplier_id` → `supplier.supplier_id`; `sku_id` → `sku.sku_id`; `supplier_id+sku_id` → `supplier_sku`  
- **Also unique:** `supplier_id+sku_id+week`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `capacity_id` | str | yes | regex `^CAP-\d{7}$` |  | yes |  |
| `supplier_id` | str | yes | regex `^SUP-\d{4}$` |  |  | FK supplier |
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku |
| `week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  |  |
| `capacity_qty` | int | yes | 0 to 1e+09 | base units / week |  | >= 0 |

## lead_time

Weeks from placing a PO to arrival, per supplier, SKU and destination.

- **Kind:** child  
- **Primary key:** `lead_time_id`  
- **Foreign keys:** `supplier_id` → `supplier.supplier_id`; `sku_id` → `sku.sku_id`; `location_id` → `location.location_id`  
- **Also unique:** `supplier_id+sku_id+location_id`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `lead_time_id` | str | yes | regex `^LT-\d{6}$` |  | yes |  |
| `supplier_id` | str | yes | regex `^SUP-\d{4}$` |  |  | FK supplier |
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku |
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  |  | FK location |
| `lead_time_weeks` | int | yes | 1 to 12 | weeks |  |  |
| `effective_from` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  | <= effective_to |
| `effective_to` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  |  |

## sku_substitute

N:M SKU-SKU: which SKU may replace another. Only approved = Y may be used.

- **Kind:** bridge  
- **Primary key:** `sku_id+substitute_sku_id`  
- **Foreign keys:** `sku_id` → `sku.sku_id`; `substitute_sku_id` → `sku.sku_id`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku (the short one) |
| `substitute_sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku, != sku_id |
| `ratio` | float | yes | 0.1 to 10 | substitute units per original unit |  | > 0 |
| `approved` | str | yes | Y, N |  |  |  |
| `effective_from` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  |  |

## bom

Bill of materials: components consumed per unit of a manufactured SKU.

- **Kind:** bridge  
- **Primary key:** `parent_sku_id+component_sku_id`  
- **Foreign keys:** `parent_sku_id` → `sku.sku_id`; `component_sku_id` → `sku.sku_id`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `parent_sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku, is_manufactured = Y |
| `component_sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku, purchased |
| `qty_per` | float | yes | 0.001 to 1000 | component base units per parent unit |  | > 0 |

## forecast_demand

Forecast demand per SKU-location per week (input, not predicted by us).

- **Kind:** transaction  
- **Primary key:** `demand_id`  
- **Foreign keys:** `sku_id` → `sku.sku_id`; `location_id` → `location.location_id`; `sku_id+location_id` → `sku_location`  
- **Also unique:** `sku_id+location_id+week`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `demand_id` | str | yes | regex `^DEM-SKU-\d{6}-LOC-\d{3}-2026W\d{2}$` |  | yes | = DEM-<sku>-<location>-<week> |
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku |
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  |  | FK location |
| `week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  | 2026W01..2026W52 |
| `qty` | int | yes | 0 to 1e+09 | uom |  | >= 0 |
| `uom` | str | yes | EA, KG, CASE, PALLET |  |  | must have a conversion |
| `confidence` | float | yes | 0 to 1 | probability |  |  |

## inventory

On-hand stock snapshot at the start of the planning week.

- **Kind:** transaction  
- **Primary key:** `inventory_id`  
- **Foreign keys:** `sku_id` → `sku.sku_id`; `location_id` → `location.location_id`; `sku_id+location_id` → `sku_location`  
- **Also unique:** `sku_id+location_id+as_of_week`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `inventory_id` | str | yes | regex `^INV-\d{6}$` |  | yes |  |
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku |
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  |  | FK location |
| `as_of_week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  | = 2026W01 |
| `on_hand_qty` | int | yes | 0 to 1e+09 | uom |  | >= 0 |
| `uom` | str | yes | EA, KG, CASE |  |  |  |

## purchase_order

Inbound orders to suppliers. status and expected_arrival_week are derived from events.

- **Kind:** transaction  
- **Primary key:** `po_id`  
- **Foreign keys:** `supplier_id` → `supplier.supplier_id`; `sku_id` → `sku.sku_id`; `location_id` → `location.location_id`; `supplier_id+sku_id` → `supplier_sku`; `sku_id+location_id` → `sku_location`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `po_id` | str | yes | regex `^PO-2026-\d{6}$` |  | yes | immutable |
| `supplier_ref` | str | yes |  |  |  | supplier confirmation no.; unique per real order |
| `supplier_id` | str | yes | regex `^SUP-\d{4}$` |  |  | FK supplier |
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku |
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  |  | FK location (destination) |
| `order_week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  | <= as-of week |
| `promised_arrival_week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  | = order_week + lead_time_weeks |
| `expected_arrival_week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  | derived: promised + sum(event delays) |
| `qty` | int | yes | 1 to 1e+09 | uom |  | > 0 |
| `uom` | str | yes | EA, KG, CASE, PALLET |  |  | must have a conversion |
| `status` | str | yes | PLACED, CONFIRMED, SHIPPED, RECEIVED, CANCELLED |  |  | derived: last event to_status |

## purchase_order_event

Append-only PO lifecycle history. Never updated in place.

- **Kind:** event  
- **Primary key:** `event_id`  
- **Foreign keys:** `po_id` → `purchase_order.po_id`  
- **Also unique:** `po_id+event_seq`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `event_id` | str | yes | regex `^POE-\d{7}$` |  | yes |  |
| `po_id` | str | yes | regex `^PO-2026-\d{6}$` |  |  | FK purchase_order |
| `event_seq` | int | yes | 1 to 100 |  |  | 1..n per PO, no gaps |
| `event_week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  | non-decreasing, <= as-of |
| `event_type` | str | yes | PLACED, CONFIRMED, DELAYED, SHIPPED, RECEIVED, CANCELLED |  |  |  |
| `from_status` | str | no | PLACED, CONFIRMED, SHIPPED, RECEIVED, CANCELLED |  |  | empty for first event |
| `to_status` | str | yes | PLACED, CONFIRMED, SHIPPED, RECEIVED, CANCELLED |  |  | allowed transition |
| `delay_weeks` | int | yes | 0 to 12 | weeks |  | > 0 only for DELAYED |
| `reason` | str | no |  |  |  |  |

## production_plan

Planned weekly output of manufactured SKUs at plants, with plant capacity.

- **Kind:** transaction  
- **Primary key:** `production_id`  
- **Foreign keys:** `sku_id` → `sku.sku_id`; `location_id` → `location.location_id`; `sku_id+location_id` → `sku_location`  
- **Also unique:** `sku_id+location_id+week`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `production_id` | str | yes | regex `^PP-2026-\d{6}$` |  | yes |  |
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  | FK sku, is_manufactured = Y |
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  |  | FK location, type PLANT |
| `week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  |  |
| `planned_qty` | int | yes | 0 to 1e+09 | base units |  | >= 0 |
| `capacity_qty` | int | yes | 0 to 1e+09 | base units |  | >= 0 |

## issue_log

Data problems the engine detected on its own, and what it did about them.

- **Kind:** output  
- **Primary key:** `issue_id`  
- **Foreign keys:** none  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `issue_id` | str | yes | regex `^ISS-\d{6}$` |  | yes |  |
| `issue_type` | str | yes | INBOUND_DOUBLE_COUNTED, SUBSTITUTE_NOT_APPROVED, SUPPLIER_CAPACITY_EXCEEDED, LEAD_TIME_IGNORED, UOM_MISMATCH |  |  |  |
| `entity` | str | yes |  |  |  | table of record_id |
| `record_id` | str | yes |  |  |  | offending record |
| `related_ids` | str | no |  |  |  | ';'-separated |
| `action_taken` | str | yes |  |  |  |  |

## firm_receipt

Each counted PO (split if capacity deferred part of it), cleaned and converted: the evidence behind pab.firm_receipts.

- **Kind:** output  
- **Primary key:** `po_id+receipt_week`  
- **Foreign keys:** `po_id` → `purchase_order.po_id`; `sku_id+location_id` → `sku_location`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `po_id` | str | yes | regex `^PO-2026-\d{6}$` |  |  | FK purchase_order |
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  |  |
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  |  |  |
| `receipt_week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  | after lead-time/capacity fixes and delays |
| `qty_base` | float | yes | 0 to 1e+12 | base units |  |  |
| `adjustment` | str | no |  |  |  | what the engine changed, if anything |

## dependent_demand

BOM explosion: component demand created by each production run.

- **Kind:** output  
- **Primary key:** `production_id+component_sku_id`  
- **Foreign keys:** `production_id` → `production_plan.production_id`; `component_sku_id` → `sku.sku_id`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `production_id` | str | yes | regex `^PP-2026-\d{6}$` |  |  |  |
| `component_sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  |  |
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  |  |  |
| `week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  |  |
| `qty_base` | float | yes | 0 to 1e+12 | base units |  | = produced x qty_per |

## planned_order

Orders the engine proposes beyond the lead-time fence to keep PAB >= 0.

- **Kind:** output  
- **Primary key:** `planned_order_id`  
- **Foreign keys:** `supplier_id` → `supplier.supplier_id`; `sku_id+location_id` → `sku_location`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `planned_order_id` | str | yes | regex `^PLN-2026-\d{6}$` |  | yes |  |
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  |  |
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  |  |  |
| `supplier_id` | str | yes | regex `^SUP-\d{4}$` |  |  | primary supplier |
| `order_week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  | = arrival - lead time, >= as-of |
| `arrival_week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  |  |
| `required_qty` | float | yes | 0 to 1e+12 | base units |  | gap to cover |
| `qty` | float | yes | 0 to 1e+12 | base units |  | >= moq unless 0; <= spare capacity |
| `capped_by_capacity` | str | yes | Y, N |  |  |  |

## pab

Projected available balance: one 'bank statement' line per SKU-location-week.

- **Kind:** output  
- **Primary key:** `sku_id+location_id+week`  
- **Foreign keys:** `sku_id+location_id` → `sku_location`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  |  |
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  |  |  |
| `week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  |  |
| `in_firm_zone` | str | yes | Y, N |  |  | Y = inside lead-time fence |
| `opening` | float | yes |  | base units |  | week 1 = on-hand; else prior closing |
| `firm_receipts` | float | yes | 0 to 1e+12 | base units |  | = sum firm_receipt |
| `production_receipts` | float | yes | 0 to 1e+12 | base units |  | min(planned, capacity) |
| `planned_receipts` | float | yes | 0 to 1e+12 | base units |  | = sum planned_order |
| `independent_demand` | float | yes | 0 to 1e+12 | base units |  | forecast, converted |
| `dependent_demand` | float | yes | 0 to 1e+12 | base units |  | = sum dependent_demand |
| `closing` | float | yes |  | base units |  | opening + receipts + production + planned - demand; negative = backorder |

## shortage

One row per unbroken run of weeks with closing < 0.

- **Kind:** output  
- **Primary key:** `shortage_id`  
- **Foreign keys:** `demand_id` → `forecast_demand.demand_id`; `sku_id+location_id` → `sku_location`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `shortage_id` | str | yes | regex `^SHORT-2026-\d{6}$` |  | yes |  |
| `sku_id` | str | yes | regex `^SKU-\d{6}$` |  |  |  |
| `location_id` | str | yes | regex `^LOC-\d{3}$` |  |  |  |
| `demand_id` | str | yes | regex `^DEM-` |  |  | demand row of the first short week |
| `start_week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  | <= end_week |
| `end_week` | str | yes | regex `^20(25|26)W\d{2}$` | ISO week |  |  |
| `duration_weeks` | int | yes | 1 to 52 | weeks |  |  |
| `peak_deficit` | float | yes | 0 to 1e+12 | base units |  | = -min(closing) in run |
| `shortfall_value` | float | yes | 0 to 1e+15 | INR |  | peak_deficit x unit_cost |
| `in_firm_zone` | str | yes | Y, N |  |  | starts inside lead-time fence |
| `priority_score` | float | yes | 0 to 1e+15 |  |  | see README |
| `priority_rank` | int | yes | 1 to 1e+09 |  | yes | 1 = fix first |
| `status` | str | yes | OPEN |  |  |  |

## shortage_cause

Why each shortage happened, with a pointer to the evidence row.

- **Kind:** output  
- **Primary key:** `shortage_id+cause_code+evidence_id`  
- **Foreign keys:** `shortage_id` → `shortage.shortage_id`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `shortage_id` | str | yes | regex `^SHORT-2026-\d{6}$` |  |  |  |
| `cause_code` | str | yes | DEMAND_SPIKE, SUPPLY_DELAY, SUPPLIER_CONSTRAINED, PRODUCTION_CONSTRAINED, INSIDE_LEAD_TIME, FORECAST_UNCERTAIN, DATA_ISSUE, LOW_COVERAGE |  |  |  |
| `evidence_entity` | str | yes |  |  |  | table of evidence_id |
| `evidence_id` | str | yes |  |  |  | row that proves the cause |
| `detail` | str | yes |  |  |  |  |

## mitigation_option

Candidate fixes per shortage with cost and service trade-offs. Infeasible ones are kept with a reason.

- **Kind:** output  
- **Primary key:** `mitigation_id`  
- **Foreign keys:** `shortage_id` → `shortage.shortage_id`  

| Field | Type | Required | Allowed values / range | Unit | Unique | Rule |
|---|---|---|---|---|---|---|
| `mitigation_id` | str | yes | regex `^MIT-SHORT-2026-\d{6}-\d{2}$` |  | yes | MIT-<shortage>-NN |
| `shortage_id` | str | yes | regex `^SHORT-2026-\d{6}$` |  |  |  |
| `mitigation_type` | str | yes | EXPEDITE_PO, ALT_SUPPLIER, TRANSFER, SUBSTITUTE, INCREASE_PRODUCTION, ACCEPT_BACKORDER |  |  |  |
| `source_ref` | str | no |  |  |  | po_id / supplier_id / location_id / sku_id |
| `qty` | float | yes | 0 to 1e+12 | base units |  |  |
| `arrival_week` | str | no | regex `^20(25|26)W\d{2}$` | ISO week |  |  |
| `total_cost` | float | yes | 0 to 1e+15 | INR |  |  |
| `units_covered` | float | yes | 0 to 1e+12 | base units |  | <= peak_deficit |
| `fill_rate` | float | yes | 0 to 1 | share |  | units_covered / peak_deficit |
| `cost_per_unit_covered` | float | no | 0 to 1e+12 | INR |  |  |
| `weeks_recovered` | int | yes | 0 to 52 | weeks |  | short weeks this option fixes |
| `feasible` | str | yes | Y, N |  |  |  |
| `rejection_reason` | str | no |  |  |  | set when feasible = N |
| `recommended` | str | yes | Y, N |  |  | at most one Y per shortage |

## ground_truth

Separate answer key in `ground_truth/ground_truth.csv`. Read only by `validate.py` and `evaluate.py`, never by `plan.py`.

| Field | Meaning |
|---|---|
| `case_id` | GT-0001… |
| `issue_type` | one of the five planted anomaly types |
| `entity` | table holding the anomalous record |
| `record_id` | the anomalous record |
| `related_ids` | other records involved (original PO, lead-time row, POs over capacity, …) |
| `expected_decision` | what a correct engine should do |
