CREATE DATABASE IF NOT EXISTS smart_campus_energy
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE smart_campus_energy;

CREATE TABLE buildings (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  building_code VARCHAR(64) NULL,
  name VARCHAR(150) NOT NULL,
  campus_code VARCHAR(64) NULL,
  address VARCHAR(255) NULL,
  description TEXT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_buildings_building_code (building_code),
  KEY idx_buildings_campus_code (campus_code),
  KEY idx_buildings_name (name)
) ENGINE=InnoDB;

CREATE TABLE meters (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  external_meter_id VARCHAR(128) NOT NULL,
  meter_name VARCHAR(150) NOT NULL,
  meter_type VARCHAR(48) NOT NULL,
  meter_function ENUM(
    'import',
    'export',
    'solar_generation',
    'bidirectional',
    'sub_meter',
    'other'
  ) NOT NULL DEFAULT 'other',
  building_id BIGINT UNSIGNED NULL,
  parent_meter_id BIGINT UNSIGNED NULL,
  register_unit VARCHAR(16) NOT NULL,
  manufacturer VARCHAR(100) NULL,
  model VARCHAR(100) NULL,
  serial_number VARCHAR(128) NULL,
  installed_at DATETIME NULL,
  decommissioned_at DATETIME NULL,
  source_type VARCHAR(32) NOT NULL,
  source_reference VARCHAR(255) NULL,
  verification_status ENUM(
    'unverified',
    'verified',
    'needs_review',
    'rejected'
  ) NOT NULL DEFAULT 'unverified',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_meters_external_meter_id (external_meter_id),
  KEY idx_meters_building_id (building_id),
  KEY idx_meters_parent_meter_id (parent_meter_id),
  KEY idx_meters_type_function (meter_type, meter_function),
  KEY idx_meters_verification_status (verification_status),
  CONSTRAINT fk_meters_building
    FOREIGN KEY (building_id) REFERENCES buildings (id)
    ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_meters_parent_meter
    FOREIGN KEY (parent_meter_id) REFERENCES meters (id)
    ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_meters_installation_dates
    CHECK (
      decommissioned_at IS NULL
      OR installed_at IS NULL
      OR decommissioned_at >= installed_at
    )
) ENGINE=InnoDB;

CREATE TABLE energy_readings (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  meter_id BIGINT UNSIGNED NOT NULL,
  reading_at DATETIME(6) NOT NULL,
  reading_type ENUM(
    'cumulative_register',
    'interval_consumption',
    'instantaneous'
  ) NOT NULL,
  previous_reading DECIMAL(20, 6) NULL,
  present_reading DECIMAL(20, 6) NULL,
  multiplier DECIMAL(16, 8) NULL,
  calculated_consumption DECIMAL(20, 6) NULL,
  measurement_unit VARCHAR(16) NOT NULL,
  source_type VARCHAR(32) NOT NULL,
  source_reference VARCHAR(255) NULL,
  source_event_id VARCHAR(128) NULL,
  verification_status ENUM(
    'unverified',
    'verified',
    'needs_review',
    'rejected'
  ) NOT NULL DEFAULT 'unverified',
  received_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_readings_meter_time_type (meter_id, reading_at, reading_type),
  UNIQUE KEY uq_readings_source_event (meter_id, source_type, source_event_id),
  KEY idx_readings_time_meter (reading_at, meter_id),
  KEY idx_readings_verification_status (verification_status),
  CONSTRAINT fk_readings_meter
    FOREIGN KEY (meter_id) REFERENCES meters (id)
    ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_readings_multiplier
    CHECK (multiplier IS NULL OR multiplier > 0),
  CONSTRAINT chk_readings_register_values
    CHECK (
      reading_type <> 'cumulative_register'
      OR (previous_reading IS NOT NULL AND present_reading IS NOT NULL)
    ),
  CONSTRAINT chk_readings_interval_value
    CHECK (
      reading_type <> 'interval_consumption'
      OR calculated_consumption IS NOT NULL
    ),
  CONSTRAINT chk_readings_instantaneous_value
    CHECK (
      reading_type <> 'instantaneous'
      OR present_reading IS NOT NULL
    )
) ENGINE=InnoDB;

CREATE TABLE tariff_schedules (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  tariff_code VARCHAR(64) NOT NULL,
  schedule_name VARCHAR(150) NULL,
  effective_from DATE NOT NULL,
  effective_to DATE NULL,
  source_type VARCHAR(32) NOT NULL,
  source_reference VARCHAR(255) NULL,
  verification_status ENUM(
    'unverified',
    'verified',
    'needs_review',
    'rejected'
  ) NOT NULL DEFAULT 'unverified',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_tariff_schedule_version (tariff_code, effective_from),
  KEY idx_tariff_schedules_effective_dates (effective_from, effective_to),
  KEY idx_tariff_schedules_verification_status (verification_status),
  CONSTRAINT chk_tariff_schedule_dates
    CHECK (effective_to IS NULL OR effective_to >= effective_from)
) ENGINE=InnoDB;

CREATE TABLE tariff_rules (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  tariff_schedule_id BIGINT UNSIGNED NOT NULL,
  rule_code VARCHAR(64) NOT NULL,
  component_code VARCHAR(64) NOT NULL,
  description VARCHAR(255) NULL,
  rate_type ENUM(
    'fixed',
    'per_unit',
    'tiered',
    'percentage',
    'formula'
  ) NOT NULL,
  rate_amount DECIMAL(18, 8) NULL,
  rate_unit VARCHAR(32) NULL,
  minimum_quantity DECIMAL(20, 6) NULL,
  maximum_quantity DECIMAL(20, 6) NULL,
  calculation_details JSON NULL,
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_tariff_rules_schedule_code (
    tariff_schedule_id,
    rule_code
  ),
  KEY idx_tariff_rules_component (component_code),
  CONSTRAINT fk_tariff_rules_schedule
    FOREIGN KEY (tariff_schedule_id) REFERENCES tariff_schedules (id)
    ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_tariff_rule_quantity_range
    CHECK (
      maximum_quantity IS NULL
      OR minimum_quantity IS NULL
      OR maximum_quantity >= minimum_quantity
    )
) ENGINE=InnoDB;

CREATE TABLE monthly_bills (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  meter_id BIGINT UNSIGNED NOT NULL,
  tariff_schedule_id BIGINT UNSIGNED NULL,
  tariff_code VARCHAR(64) NULL,
  billing_period_start DATE NOT NULL,
  billing_period_end DATE NOT NULL,
  bill_date DATE NULL,
  revision_number SMALLINT UNSIGNED NOT NULL DEFAULT 1,
  bill_reference VARCHAR(128) NULL,
  total_units_actual DECIMAL(20, 6) NULL,
  total_units_estimated DECIMAL(20, 6) NULL,
  payable_amount_actual DECIMAL(18, 4) NULL,
  payable_amount_estimated DECIMAL(18, 4) NULL,
  currency_code CHAR(3) NULL,
  source_type VARCHAR(32) NOT NULL,
  source_reference VARCHAR(255) NULL,
  verification_status ENUM(
    'unverified',
    'verified',
    'needs_review',
    'rejected'
  ) NOT NULL DEFAULT 'unverified',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_monthly_bills_period_revision (
    meter_id,
    billing_period_start,
    billing_period_end,
    revision_number
  ),
  UNIQUE KEY uq_monthly_bills_meter_reference (meter_id, bill_reference),
  KEY idx_monthly_bills_period (billing_period_start, billing_period_end),
  KEY idx_monthly_bills_tariff_schedule (tariff_schedule_id),
  KEY idx_monthly_bills_verification_status (verification_status),
  CONSTRAINT fk_monthly_bills_meter
    FOREIGN KEY (meter_id) REFERENCES meters (id)
    ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT fk_monthly_bills_tariff_schedule
    FOREIGN KEY (tariff_schedule_id) REFERENCES tariff_schedules (id)
    ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_monthly_bills_period
    CHECK (billing_period_end >= billing_period_start),
  CONSTRAINT chk_monthly_bills_revision
    CHECK (revision_number >= 1),
  CONSTRAINT chk_monthly_bills_nonnegative_totals
    CHECK (
      (total_units_actual IS NULL OR total_units_actual >= 0)
      AND (total_units_estimated IS NULL OR total_units_estimated >= 0)
      AND (payable_amount_actual IS NULL OR payable_amount_actual >= 0)
      AND (payable_amount_estimated IS NULL OR payable_amount_estimated >= 0)
    )
) ENGINE=InnoDB;

CREATE TABLE bill_line_items (
  id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  monthly_bill_id BIGINT UNSIGNED NOT NULL,
  tariff_rule_id BIGINT UNSIGNED NULL,
  line_number SMALLINT UNSIGNED NOT NULL,
  component_type ENUM(
    'fixed_charge',
    'energy_charge',
    'surcharge',
    'adjustment',
    'tax',
    'total_payable',
    'other'
  ) NOT NULL DEFAULT 'other',
  component_description VARCHAR(500) NOT NULL,
  original_amount DECIMAL(18, 4) NOT NULL,
  currency_code CHAR(3) NULL,
  source_reference VARCHAR(255) NULL,
  verification_status ENUM(
    'unverified',
    'verified',
    'needs_review',
    'rejected'
  ) NOT NULL DEFAULT 'unverified',
  created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
    ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (id),
  UNIQUE KEY uq_bill_line_items_line_number (monthly_bill_id, line_number),
  KEY idx_bill_line_items_tariff_rule (tariff_rule_id),
  KEY idx_bill_line_items_component_type (component_type),
  CONSTRAINT fk_bill_line_items_bill
    FOREIGN KEY (monthly_bill_id) REFERENCES monthly_bills (id)
    ON UPDATE RESTRICT ON DELETE CASCADE,
  CONSTRAINT fk_bill_line_items_tariff_rule
    FOREIGN KEY (tariff_rule_id) REFERENCES tariff_rules (id)
    ON DELETE RESTRICT ON UPDATE RESTRICT,
  CONSTRAINT chk_bill_line_items_line_number
    CHECK (line_number >= 1)
) ENGINE=InnoDB;
