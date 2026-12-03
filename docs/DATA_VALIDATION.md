# Dataset Ingestion and Validation (Phase 2A)

This phase provides read-only Excel/CSV ingestion, validation, structured reports,
and an import-candidate preview. It does **not** connect to MySQL or insert data.
It does not train models or modify source workbooks.

## Run validation

Install backend dependencies if needed, then from the repository root:

```bash
cd backend
python -m pip install -r requirements.txt
python -m app.cli.validate_dataset
```

By default, the command reads `dataset/raw/Electricity_Bills_Jan2025_Oct2026.xlsx`,
validates the `Bill Details` worksheet, and writes:

- `reports/phase2a_validation.json`
- `reports/phase2a_import_preview.csv`

These output paths are Git-ignored. To validate a CSV or another workbook:

```bash
python -m app.cli.validate_dataset \
  --input /path/to/energy-data.csv \
  --report /path/to/validation.json \
  --preview /path/to/import-preview.csv
```

For Excel, `--sheet` selects the worksheet (default `Bill Details`). The heading
row is located by its required column names, rather than a fixed row number.
The reader records the source sheet/row, workbook SHA-256, formulas and available
cached values. If an Excel formula has no cached result, the resulting value is
reported as unavailable; the validator does not calculate or replace it.

The CLI exits with status 2 and a concise error if the source cannot be read or
required columns are absent. The command does not create a Flask app, initialize
an SQLAlchemy engine, open a database connection, or write database records.

## Validation and evidence rules

The validator preserves source cell values and emits findings instead of fixing
source data. It checks:

- Required headings and required monthly values; supported date/numeric types.
- Negative cumulative readings and consumption, non-positive multipliers, and
  cumulative register decreases.
- Import/export/solar register delta × multiplier against source consumption;
  import minus export against net grid consumption.
- Duplicate billing periods, overlapping periods, gaps in period-start months,
  and register continuity between contiguous periods.
- Bill component sums against the printed total, and total bill/arrears/credits
  against net payable.
- Evidence status, missing bill values, and whether source summary totals or
  averages appear to include estimated monthly values.

Record evidence is classified separately from validation status:

| Evidence status | Meaning |
| --- | --- |
| `verified_actual` | Explicitly marked verified in the input. |
| `unverified_actual` | Source bill amount/readings are present but lack explicit verification. |
| `estimated` | Explicitly identified as estimated/inferred in notes or status. This takes precedence over a contradictory verified status and raises a review finding. |
| `missing` | Evidence is absent or not classifiable as actual/estimated. |
| `rejected` | Explicitly rejected/invalid by source status. |

`valid`, `review`, and `rejected` describe validation status, not whether a
record is actual. The verified-actual aggregates include only `verified_actual`
records. The model-training record count remains zero. Estimated values are
retained in a separate aggregate and marked `estimated_comparison_only` in the
preview; they are not treated as actuals.

The report also has a separate exploratory consumption-model eligibility
assessment. It considers only unverified actual records with a valid one-month
billing period, complete numeric import/export readings and consumption,
non-negative consumption, a positive meter constant, passing register and net
consumption calculations, and no duplicate, overlapping, or continuity-flagged
periods. Financial reconciliation warnings are retained in the record's
`exploratory_training_reasons` but do not by themselves exclude a consumption
candidate. Each record reports `exploratory_training_eligible`,
`exploratory_training_status`, and `exploratory_training_reasons`; the candidate
count is included in report summary and aggregates.

This assessment does not change evidence or validation status and is not
database approval. Exploratory candidates remain `unverified_actual`, remain
ineligible for database import, and do not increment
`model_training_records`. No model is trained by the validation command.

## Report and preview contents

The JSON report includes source identity/hash, record counts, evidence counts,
missing-field counts, duplicate periods, findings, bill reconciliation issues,
continuity warnings, missing months/bill periods, and separate aggregates.
Findings retain a source reference and relevant source values for manual review.

The CSV preview contains candidate record type, source reference, period,
evidence status, database eligibility, blocking reasons, and a JSON payload.
Current candidates cover `energy_readings`, `monthly_bills`, and
`bill_line_items`. A candidate is not an insert request; all current workbook
candidates are blocked until manual verification and required mappings exist.
No building, meter, tariff, or tariff-rule rows are inferred or proposed from
unsupported assumptions.

## Current schema/mapping limits

The existing seven-table schema remains unchanged. The workbook does not
reliably establish database `meter_id`, building association, physical register
unit, bill-to-meter relationship, currency, original invoice verification, or
authoritative tariff rules. Its June 2026 values (64,320 kWh import, 3,660 kWh
export, 60,660 kWh net) are estimates, not verified bill readings. The schema
has no explicit estimate flag on `energy_readings`, and estimated records must
not be inserted as actual readings. They remain comparison-only.

Before a later import phase, manually verify meter/account mapping, units,
invoice values and line-item descriptions, tariff source documents, bill date
and period conventions, and how estimated readings will be represented without
mixing them with verified actuals. Obtain approval before any schema change.

## Tests

Synthetic CSV/XLSX fixtures exercise parsing and validation. They are temporary
test data only and are never inserted into the college database. Run the
backend tests from `backend/`:

```bash
python -m unittest discover -s tests -v
```
