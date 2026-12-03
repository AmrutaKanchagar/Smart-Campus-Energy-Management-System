# Database Design

## Scope and principles

The MySQL schema is in [`backend/app/database/schema.sql`](../backend/app/database/schema.sql). It creates an empty database structure only. It does not insert buildings, meter readings, bills, tariffs, or other example records.

The schema targets MySQL 8.0.16 or later so `CHECK` constraints are enforced. All tables use InnoDB, `utf8mb4`, explicit primary keys, and foreign keys. Numeric readings and monetary amounts use `DECIMAL`; timestamps use `DATETIME(6)` where source event precision is useful.

This is a fresh-schema script, not a migration. It deliberately does not use `CREATE TABLE IF NOT EXISTS`: if tables from an older schema already exist, execution stops rather than silently treating those tables as upgraded. Back up existing data and write/review a migration before applying this design to an existing database.

### Reading values are not bill consumption

`energy_readings` retains the reading type and the source register values independently from `calculated_consumption`:

- `cumulative_register` stores the previous and present cumulative register values. A register delta can be calculated from those values and the applicable multiplier; it is not itself a monthly consumption total.
- `interval_consumption` stores consumption for the interval identified by `reading_at`.
- `instantaneous` stores a point-in-time measurement in `present_reading` (for example power or voltage, with its measurement unit).
- `monthly_bills.total_units_actual` and `total_units_estimated` are values as reported on the bill. They are separate from meter register readings and separately tracked estimates.

The application importing data is responsible for preserving the source values and calculating a delta only according to the source meter's measurement convention. The schema does not compute or infer consumption.

## Data dictionary

### `buildings`

Campus building identity and descriptive metadata.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | `BIGINT UNSIGNED` | Primary key. |
| `building_code` | `VARCHAR(64) NULL` | Optional source/campus identifier; unique when supplied. |
| `name` | `VARCHAR(150)` | Building name. |
| `campus_code` | `VARCHAR(64) NULL` | Optional campus grouping identifier. |
| `address` | `VARCHAR(255) NULL` | Optional address. |
| `description` | `TEXT NULL` | Optional descriptive metadata. |
| `created_at`, `updated_at` | `TIMESTAMP` | Row creation and last update times. |

### `meters`

Meter identity, classification, installation information, and optional placement in the building/sub-meter hierarchy.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | `BIGINT UNSIGNED` | Primary key. |
| `external_meter_id` | `VARCHAR(128)` | Required unique identifier from the meter owner/source. |
| `meter_name` | `VARCHAR(150)` | Human-readable meter name. |
| `meter_type` | `VARCHAR(48)` | Extensible meter type supplied by the source/integration. |
| `meter_function` | `ENUM` | `import`, `export`, `solar_generation`, `bidirectional`, `sub_meter`, or `other`. |
| `building_id` | `BIGINT UNSIGNED NULL` | Optional building; `NULL` is valid for a campus-level meter. |
| `parent_meter_id` | `BIGINT UNSIGNED NULL` | Optional parent for a sub-meter relationship. |
| `register_unit` | `VARCHAR(16)` | Unit used by the meter register (for example, as supplied by the integration). |
| `manufacturer`, `model`, `serial_number` | `VARCHAR` | Optional installation/device identification. |
| `installed_at`, `decommissioned_at` | `DATETIME NULL` | Optional lifecycle timestamps. |
| `source_type` | `VARCHAR(32)` | Origin category, such as a manual import or an IoT integration. |
| `source_reference` | `VARCHAR(255) NULL` | Optional external record/device reference. |
| `verification_status` | `ENUM` | `unverified` (default), `verified`, `needs_review`, or `rejected`. |
| `created_at`, `updated_at` | `TIMESTAMP` | Row creation and last update times. |

### `energy_readings`

Actual measurements received for a meter. The uniqueness key prevents more than one row for a meter, event time, and reading type.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | `BIGINT UNSIGNED` | Primary key. |
| `meter_id` | `BIGINT UNSIGNED` | Required meter foreign key. |
| `reading_at` | `DATETIME(6)` | Event time provided for the observation. |
| `reading_type` | `ENUM` | `cumulative_register`, `interval_consumption`, or `instantaneous`. |
| `previous_reading`, `present_reading` | `DECIMAL(20,6) NULL` | Original meter values where applicable. Cumulative records require both values. |
| `multiplier` | `DECIMAL(16,8) NULL` | Source/calibration multiplier, if supplied; must be positive. |
| `calculated_consumption` | `DECIMAL(20,6) NULL` | Separately stored calculated or source-reported interval value. Required for interval records; never populated by a schema formula. |
| `measurement_unit` | `VARCHAR(16)` | Unit for the measurement/consumption value. |
| `source_type` | `VARCHAR(32)` | Origin category. |
| `source_reference` | `VARCHAR(255) NULL` | Optional import/device reference. |
| `source_event_id` | `VARCHAR(128) NULL` | Optional source event identifier for idempotent IoT ingestion. |
| `verification_status` | `ENUM` | Verification state; defaults to `unverified`. |
| `received_at` | `TIMESTAMP(6)` | Backend receipt time, distinct from event time. |
| `created_at`, `updated_at` | `TIMESTAMP` | Row creation and last update times. |

### `tariff_schedules`

Versioned tariff-code records. A schedule is a dated version; historical versions are kept rather than overwritten.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | `BIGINT UNSIGNED` | Primary key and version reference. |
| `tariff_code` | `VARCHAR(64)` | Code as provided by the tariff source. |
| `schedule_name` | `VARCHAR(150) NULL` | Optional source name. |
| `effective_from`, `effective_to` | `DATE` | Inclusive effective date range; an open end is allowed. |
| `source_type`, `source_reference` | `VARCHAR` | Provenance of the tariff data. |
| `verification_status` | `ENUM` | Verification state; defaults to `unverified`. |
| `created_at`, `updated_at` | `TIMESTAMP` | Row creation and last update times. |

No tariff values or effective schedules are assumed. Overlapping date ranges are not constrained by MySQL; tariff imports must validate them against the authoritative source.

### `tariff_rules`

Rate/calculation components belonging to one tariff schedule version.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | `BIGINT UNSIGNED` | Primary key. |
| `tariff_schedule_id` | `BIGINT UNSIGNED` | Required schedule foreign key. |
| `rule_code` | `VARCHAR(64)` | Unique rule identifier within a schedule. |
| `component_code` | `VARCHAR(64)` | Extensible component category/code. |
| `description` | `VARCHAR(255) NULL` | Optional source description. |
| `rate_type` | `ENUM` | `fixed`, `per_unit`, `tiered`, `percentage`, or `formula`. |
| `rate_amount` | `DECIMAL(18,8) NULL` | Rate only where the authoritative rule provides a scalar rate. |
| `rate_unit` | `VARCHAR(32) NULL` | Unit/basis for a scalar rate. |
| `minimum_quantity`, `maximum_quantity` | `DECIMAL(20,6) NULL` | Optional inclusive quantity bounds. |
| `calculation_details` | `JSON NULL` | Source-derived details for tiers or non-scalar formulas. |
| `created_at`, `updated_at` | `TIMESTAMP` | Row creation and last update times. |

Nullable rate fields allow the schema to represent rules whose full calculation is supplied as details; they are not defaults or inferred rates.

### `monthly_bills`

One revision of a bill for a meter and billing period. A period with no bill is represented by no row; do not create placeholder bills.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | `BIGINT UNSIGNED` | Primary key. |
| `meter_id` | `BIGINT UNSIGNED` | Required meter foreign key, including campus-level meters. |
| `tariff_schedule_id` | `BIGINT UNSIGNED NULL` | Optional exact tariff schedule version foreign key when identified. |
| `tariff_code` | `VARCHAR(64) NULL` | Code transcribed from the bill, preserved as a source snapshot. |
| `billing_period_start`, `billing_period_end` | `DATE` | Inclusive bill period; end must not precede start. |
| `bill_date` | `DATE NULL` | Date shown on the bill, if available. |
| `revision_number` | `SMALLINT UNSIGNED` | Bill revision, starts at 1; permits corrected/reissued bills. |
| `bill_reference` | `VARCHAR(128) NULL` | Optional supplier bill identifier; unique per meter when supplied. |
| `total_units_actual`, `total_units_estimated` | `DECIMAL(20,6) NULL` | Actual and estimated units kept in separate fields. |
| `payable_amount_actual`, `payable_amount_estimated` | `DECIMAL(18,4) NULL` | Actual and estimated payable amounts kept separately. |
| `currency_code` | `CHAR(3) NULL` | Currency as identified by the bill/source; no currency is assumed. |
| `source_type`, `source_reference` | `VARCHAR` | Provenance of the bill record. |
| `verification_status` | `ENUM` | Verification state; defaults to `unverified`. |
| `created_at`, `updated_at` | `TIMESTAMP` | Row creation and last update times. |

### `bill_line_items`

Source line descriptions and original amounts for individual bill components.

| Column | Type | Meaning |
| --- | --- | --- |
| `id` | `BIGINT UNSIGNED` | Primary key. |
| `monthly_bill_id` | `BIGINT UNSIGNED` | Required parent bill; line items are deleted with the bill. |
| `tariff_rule_id` | `BIGINT UNSIGNED NULL` | Optional identified tariff rule foreign key. |
| `line_number` | `SMALLINT UNSIGNED` | Original/order-preserving line position within the bill. |
| `component_type` | `ENUM` | Fixed charge, energy charge, surcharge, adjustment, tax, total payable, or other. |
| `component_description` | `VARCHAR(500)` | Description transcribed from the original bill. |
| `original_amount` | `DECIMAL(18,4)` | Amount as shown on the source bill; adjustments may be negative. |
| `currency_code` | `CHAR(3) NULL` | Currency as identified by the bill/source. |
| `source_reference` | `VARCHAR(255) NULL` | Optional line-level source location/reference. |
| `verification_status` | `ENUM` | Verification state; defaults to `unverified`. |
| `created_at`, `updated_at` | `TIMESTAMP` | Row creation and last update times. |

## Relationships

- One `buildings` row can have zero or more `meters`. A campus-level meter has `meters.building_id = NULL`.
- A meter can optionally point to a parent meter, allowing a sub-meter hierarchy. Both the building and parent references are restricted from deletion while meters depend on them.
- One meter can have many `energy_readings` and many `monthly_bills`.
- One `tariff_schedules` version can have multiple `tariff_rules`; each bill may optionally reference the exact schedule version used.
- One bill can have ordered `bill_line_items`. A line may optionally identify its tariff rule; otherwise the original bill line is still retained.
- Tariff code and schedule identifiers on a bill are source evidence. When both are populated, ingestion must ensure that the schedule corresponds to the transcribed code.

## Constraints and indexes

- Unique building codes, external meter IDs, meter/time/type readings, source event IDs per meter/source, tariff versions per code/effective start, tariff rules per schedule/rule code, bill revisions per meter/period, optional bill references per meter, and line positions per bill prevent common duplicates.
- Foreign keys use `RESTRICT` to protect meter, tariff, and bill history; bill line items use `CASCADE` because they have no meaning without their bill.
- Checks validate date ranges, revision/line numbers, positive multipliers, relevant reading values, and nonnegative bill totals. They do not invent, normalize, or calculate domain values.
- Indexes support meter-to-building lookup, time-ordered reading/bill queries, verification queues, and tariff lookups.

The database cannot enforce a meter not referring to itself as its parent (MySQL disallows an `AUTO_INCREMENT` column in a `CHECK` constraint), uniqueness of a nullable external event/reference under all source semantics, a bill's schedule code matching its snapshot, or prevent overlapping tariff effective periods. Validate these in the ingestion/application layer.

## Create the database and execute the schema

Use MySQL 8.0.16+ and a MySQL account allowed to create the database and tables. From the repository root:

```bash
mysql -u your_mysql_user -p < backend/app/database/schema.sql
```

The MySQL client prompts for the password. Alternatively, connect to MySQL first and execute the SQL file from that client. The file creates and selects `smart_campus_energy`; it inserts no records.

Verify after execution with:

```sql
USE smart_campus_energy;
SHOW TABLES;
SHOW CREATE TABLE energy_readings;
```

The schema was executed successfully against MySQL 8.0.46 in a temporary validation server. This validated DDL creation only; no building, meter, bill, or reading records were inserted.
