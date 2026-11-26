-- Generated from src/schema.py. SQLite / PostgreSQL compatible DDL.

CREATE TABLE sku (
  sku_id TEXT NOT NULL,
  sku_name TEXT NOT NULL,
  category TEXT NOT NULL CHECK (category IN ('FERTILISER', 'SEEDS', 'PESTICIDE', 'IRRIGATION', 'TOOLS', 'FEED')),
  base_uom TEXT NOT NULL CHECK (base_uom IN ('EA', 'KG')),
  case_size INTEGER NOT NULL,
  unit_cost REAL NOT NULL,
  criticality TEXT NOT NULL CHECK (criticality IN ('A', 'B', 'C')),
  is_manufactured TEXT NOT NULL CHECK (is_manufactured IN ('Y', 'N')),
  PRIMARY KEY (sku_id)
);

CREATE TABLE location (
  location_id TEXT NOT NULL,
  location_name TEXT NOT NULL,
  location_type TEXT NOT NULL CHECK (location_type IN ('PLANT', 'DC', 'STORE')),
  region TEXT NOT NULL CHECK (region IN ('NORTH', 'SOUTH', 'EAST', 'WEST')),
  PRIMARY KEY (location_id)
);

CREATE TABLE supplier (
  supplier_id TEXT NOT NULL,
  supplier_name TEXT NOT NULL,
  region TEXT NOT NULL CHECK (region IN ('NORTH', 'SOUTH', 'EAST', 'WEST')),
  reliability_score REAL NOT NULL,
  PRIMARY KEY (supplier_id)
);

CREATE TABLE uom_conversion (
  sku_id TEXT NOT NULL,
  from_uom TEXT NOT NULL CHECK (from_uom IN ('EA', 'KG', 'CASE')),
  to_uom TEXT NOT NULL CHECK (to_uom IN ('EA', 'KG')),
  factor REAL NOT NULL,
  PRIMARY KEY (sku_id, from_uom),
  FOREIGN KEY (sku_id) REFERENCES sku (sku_id)
);

CREATE TABLE sku_location (
  sku_id TEXT NOT NULL,
  location_id TEXT NOT NULL,
  primary_supplier_id TEXT,
  PRIMARY KEY (sku_id, location_id),
  FOREIGN KEY (sku_id) REFERENCES sku (sku_id),
  FOREIGN KEY (location_id) REFERENCES location (location_id),
  FOREIGN KEY (primary_supplier_id) REFERENCES supplier (supplier_id)
);

CREATE TABLE supplier_sku (
  supplier_id TEXT NOT NULL,
  sku_id TEXT NOT NULL,
  is_primary TEXT NOT NULL CHECK (is_primary IN ('Y', 'N')),
  moq INTEGER NOT NULL,
  unit_price REAL NOT NULL,
  effective_from TEXT NOT NULL,
  effective_to TEXT NOT NULL,
  PRIMARY KEY (supplier_id, sku_id),
  FOREIGN KEY (supplier_id) REFERENCES supplier (supplier_id),
  FOREIGN KEY (sku_id) REFERENCES sku (sku_id)
);

CREATE TABLE supplier_capacity (
  capacity_id TEXT NOT NULL,
  supplier_id TEXT NOT NULL,
  sku_id TEXT NOT NULL,
  week TEXT NOT NULL,
  capacity_qty INTEGER NOT NULL,
  PRIMARY KEY (capacity_id),
  UNIQUE (supplier_id, sku_id, week),
  FOREIGN KEY (supplier_id) REFERENCES supplier (supplier_id),
  FOREIGN KEY (sku_id) REFERENCES sku (sku_id),
  FOREIGN KEY (supplier_id, sku_id) REFERENCES supplier_sku (supplier_id, sku_id)
);

CREATE TABLE lead_time (
  lead_time_id TEXT NOT NULL,
  supplier_id TEXT NOT NULL,
  sku_id TEXT NOT NULL,
  location_id TEXT NOT NULL,
  lead_time_weeks INTEGER NOT NULL,
  effective_from TEXT NOT NULL,
  effective_to TEXT NOT NULL,
  PRIMARY KEY (lead_time_id),
  UNIQUE (supplier_id, sku_id, location_id),
  FOREIGN KEY (supplier_id) REFERENCES supplier (supplier_id),
  FOREIGN KEY (sku_id) REFERENCES sku (sku_id),
  FOREIGN KEY (location_id) REFERENCES location (location_id)
);

CREATE TABLE sku_substitute (
  sku_id TEXT NOT NULL,
  substitute_sku_id TEXT NOT NULL,
  ratio REAL NOT NULL,
  approved TEXT NOT NULL CHECK (approved IN ('Y', 'N')),
  effective_from TEXT NOT NULL,
  PRIMARY KEY (sku_id, substitute_sku_id),
  FOREIGN KEY (sku_id) REFERENCES sku (sku_id),
  FOREIGN KEY (substitute_sku_id) REFERENCES sku (sku_id)
);

CREATE TABLE bom (
  parent_sku_id TEXT NOT NULL,
  component_sku_id TEXT NOT NULL,
  qty_per REAL NOT NULL,
  PRIMARY KEY (parent_sku_id, component_sku_id),
  FOREIGN KEY (parent_sku_id) REFERENCES sku (sku_id),
  FOREIGN KEY (component_sku_id) REFERENCES sku (sku_id)
);

CREATE TABLE forecast_demand (
  demand_id TEXT NOT NULL,
  sku_id TEXT NOT NULL,
  location_id TEXT NOT NULL,
  week TEXT NOT NULL,
  qty INTEGER NOT NULL,
  uom TEXT NOT NULL CHECK (uom IN ('EA', 'KG', 'CASE', 'PALLET')),
  confidence REAL NOT NULL,
  PRIMARY KEY (demand_id),
  UNIQUE (sku_id, location_id, week),
  FOREIGN KEY (sku_id) REFERENCES sku (sku_id),
  FOREIGN KEY (location_id) REFERENCES location (location_id),
  FOREIGN KEY (sku_id, location_id) REFERENCES sku_location (sku_id, location_id)
);

CREATE TABLE inventory (
  inventory_id TEXT NOT NULL,
  sku_id TEXT NOT NULL,
  location_id TEXT NOT NULL,
  as_of_week TEXT NOT NULL,
  on_hand_qty INTEGER NOT NULL,
  uom TEXT NOT NULL CHECK (uom IN ('EA', 'KG', 'CASE')),
  PRIMARY KEY (inventory_id),
  UNIQUE (sku_id, location_id, as_of_week),
  FOREIGN KEY (sku_id) REFERENCES sku (sku_id),
  FOREIGN KEY (location_id) REFERENCES location (location_id),
  FOREIGN KEY (sku_id, location_id) REFERENCES sku_location (sku_id, location_id)
);

CREATE TABLE purchase_order (
  po_id TEXT NOT NULL,
  supplier_ref TEXT NOT NULL,
  supplier_id TEXT NOT NULL,
  sku_id TEXT NOT NULL,
  location_id TEXT NOT NULL,
  order_week TEXT NOT NULL,
  promised_arrival_week TEXT NOT NULL,
  expected_arrival_week TEXT NOT NULL,
  qty INTEGER NOT NULL,
  uom TEXT NOT NULL CHECK (uom IN ('EA', 'KG', 'CASE', 'PALLET')),
  status TEXT NOT NULL CHECK (status IN ('PLACED', 'CONFIRMED', 'SHIPPED', 'RECEIVED', 'CANCELLED')),
  PRIMARY KEY (po_id),
  FOREIGN KEY (supplier_id) REFERENCES supplier (supplier_id),
  FOREIGN KEY (sku_id) REFERENCES sku (sku_id),
  FOREIGN KEY (location_id) REFERENCES location (location_id),
  FOREIGN KEY (supplier_id, sku_id) REFERENCES supplier_sku (supplier_id, sku_id),
  FOREIGN KEY (sku_id, location_id) REFERENCES sku_location (sku_id, location_id)
);

CREATE TABLE purchase_order_event (
  event_id TEXT NOT NULL,
  po_id TEXT NOT NULL,
  event_seq INTEGER NOT NULL,
  event_week TEXT NOT NULL,
  event_type TEXT NOT NULL CHECK (event_type IN ('PLACED', 'CONFIRMED', 'DELAYED', 'SHIPPED', 'RECEIVED', 'CANCELLED')),
  from_status TEXT CHECK (from_status IN ('PLACED', 'CONFIRMED', 'SHIPPED', 'RECEIVED', 'CANCELLED') OR from_status IS NULL),
  to_status TEXT NOT NULL CHECK (to_status IN ('PLACED', 'CONFIRMED', 'SHIPPED', 'RECEIVED', 'CANCELLED')),
  delay_weeks INTEGER NOT NULL,
  reason TEXT,
  PRIMARY KEY (event_id),
  UNIQUE (po_id, event_seq),
  FOREIGN KEY (po_id) REFERENCES purchase_order (po_id)
);

CREATE TABLE production_plan (
  production_id TEXT NOT NULL,
  sku_id TEXT NOT NULL,
  location_id TEXT NOT NULL,
  week TEXT NOT NULL,
  planned_qty INTEGER NOT NULL,
  capacity_qty INTEGER NOT NULL,
  PRIMARY KEY (production_id),
  UNIQUE (sku_id, location_id, week),
  FOREIGN KEY (sku_id) REFERENCES sku (sku_id),
  FOREIGN KEY (location_id) REFERENCES location (location_id),
  FOREIGN KEY (sku_id, location_id) REFERENCES sku_location (sku_id, location_id)
);

CREATE TABLE issue_log (
  issue_id TEXT NOT NULL,
  issue_type TEXT NOT NULL CHECK (issue_type IN ('INBOUND_DOUBLE_COUNTED', 'SUBSTITUTE_NOT_APPROVED', 'SUPPLIER_CAPACITY_EXCEEDED', 'LEAD_TIME_IGNORED', 'UOM_MISMATCH')),
  entity TEXT NOT NULL,
  record_id TEXT NOT NULL,
  related_ids TEXT,
  action_taken TEXT NOT NULL,
  PRIMARY KEY (issue_id)
);

CREATE TABLE firm_receipt (
  po_id TEXT NOT NULL,
  sku_id TEXT NOT NULL,
  location_id TEXT NOT NULL,
  receipt_week TEXT NOT NULL,
  qty_base REAL NOT NULL,
  adjustment TEXT,
  PRIMARY KEY (po_id, receipt_week),
  FOREIGN KEY (po_id) REFERENCES purchase_order (po_id),
  FOREIGN KEY (sku_id, location_id) REFERENCES sku_location (sku_id, location_id)
);

CREATE TABLE dependent_demand (
  production_id TEXT NOT NULL,
  component_sku_id TEXT NOT NULL,
  location_id TEXT NOT NULL,
  week TEXT NOT NULL,
  qty_base REAL NOT NULL,
  PRIMARY KEY (production_id, component_sku_id),
  FOREIGN KEY (production_id) REFERENCES production_plan (production_id),
  FOREIGN KEY (component_sku_id) REFERENCES sku (sku_id)
);

CREATE TABLE planned_order (
  planned_order_id TEXT NOT NULL,
  sku_id TEXT NOT NULL,
  location_id TEXT NOT NULL,
  supplier_id TEXT NOT NULL,
  order_week TEXT NOT NULL,
  arrival_week TEXT NOT NULL,
  required_qty REAL NOT NULL,
  qty REAL NOT NULL,
  capped_by_capacity TEXT NOT NULL CHECK (capped_by_capacity IN ('Y', 'N')),
  PRIMARY KEY (planned_order_id),
  FOREIGN KEY (supplier_id) REFERENCES supplier (supplier_id),
  FOREIGN KEY (sku_id, location_id) REFERENCES sku_location (sku_id, location_id)
);

CREATE TABLE pab (
  sku_id TEXT NOT NULL,
  location_id TEXT NOT NULL,
  week TEXT NOT NULL,
  in_firm_zone TEXT NOT NULL CHECK (in_firm_zone IN ('Y', 'N')),
  opening REAL NOT NULL,
  firm_receipts REAL NOT NULL,
  production_receipts REAL NOT NULL,
  planned_receipts REAL NOT NULL,
  independent_demand REAL NOT NULL,
  dependent_demand REAL NOT NULL,
  closing REAL NOT NULL,
  PRIMARY KEY (sku_id, location_id, week),
  FOREIGN KEY (sku_id, location_id) REFERENCES sku_location (sku_id, location_id)
);

CREATE TABLE shortage (
  shortage_id TEXT NOT NULL,
  sku_id TEXT NOT NULL,
  location_id TEXT NOT NULL,
  demand_id TEXT NOT NULL,
  start_week TEXT NOT NULL,
  end_week TEXT NOT NULL,
  duration_weeks INTEGER NOT NULL,
  peak_deficit REAL NOT NULL,
  shortfall_value REAL NOT NULL,
  in_firm_zone TEXT NOT NULL CHECK (in_firm_zone IN ('Y', 'N')),
  priority_score REAL NOT NULL,
  priority_rank INTEGER NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('OPEN')),
  PRIMARY KEY (shortage_id),
  FOREIGN KEY (demand_id) REFERENCES forecast_demand (demand_id),
  FOREIGN KEY (sku_id, location_id) REFERENCES sku_location (sku_id, location_id)
);

CREATE TABLE shortage_cause (
  shortage_id TEXT NOT NULL,
  cause_code TEXT NOT NULL CHECK (cause_code IN ('DEMAND_SPIKE', 'SUPPLY_DELAY', 'SUPPLIER_CONSTRAINED', 'PRODUCTION_CONSTRAINED', 'INSIDE_LEAD_TIME', 'FORECAST_UNCERTAIN', 'DATA_ISSUE', 'LOW_COVERAGE')),
  evidence_entity TEXT NOT NULL,
  evidence_id TEXT NOT NULL,
  detail TEXT NOT NULL,
  PRIMARY KEY (shortage_id, cause_code, evidence_id),
  FOREIGN KEY (shortage_id) REFERENCES shortage (shortage_id)
);

CREATE TABLE mitigation_option (
  mitigation_id TEXT NOT NULL,
  shortage_id TEXT NOT NULL,
  mitigation_type TEXT NOT NULL CHECK (mitigation_type IN ('EXPEDITE_PO', 'ALT_SUPPLIER', 'TRANSFER', 'SUBSTITUTE', 'INCREASE_PRODUCTION', 'ACCEPT_BACKORDER')),
  source_ref TEXT,
  qty REAL NOT NULL,
  arrival_week TEXT,
  total_cost REAL NOT NULL,
  units_covered REAL NOT NULL,
  fill_rate REAL NOT NULL,
  cost_per_unit_covered REAL,
  weeks_recovered INTEGER NOT NULL,
  feasible TEXT NOT NULL CHECK (feasible IN ('Y', 'N')),
  rejection_reason TEXT,
  recommended TEXT NOT NULL CHECK (recommended IN ('Y', 'N')),
  PRIMARY KEY (mitigation_id),
  FOREIGN KEY (shortage_id) REFERENCES shortage (shortage_id)
);

CREATE TABLE ground_truth (
  case_id TEXT PRIMARY KEY,
  issue_type TEXT NOT NULL,
  entity TEXT NOT NULL,
  record_id TEXT NOT NULL,
  related_ids TEXT,
  expected_decision TEXT NOT NULL
);
