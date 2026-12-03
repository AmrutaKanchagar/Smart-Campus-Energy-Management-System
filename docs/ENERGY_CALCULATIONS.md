# Phase 1 Read-Only Energy Calculations

The Phase 1 service reuses the existing workbook ingestion and dataset
validation pipeline, then reports derived grid, solar, and bill calculations.
It is a read-only analysis: it does not connect to MySQL, modify source files,
estimate tariffs, or calculate solar self-consumption or savings.

Run from `backend/`:

```bash
python -m app.cli.calculate_energy
```

By default, the command reads the `Bill Details` worksheet in
`dataset/raw/Electricity_Bills_Jan2025_Oct2026.xlsx` and writes
`reports/phase1_energy_calculations.json`. Use `--input`, `--sheet`, and
`--report` to select another input or output location.

## Calculation and evidence rules

- Import and export are register differences multiplied by the applicable
  multiplier from the source record. Net grid consumption is calculated import
  minus calculated export. The source readings, multipliers, source-entered or
  formula-cached consumption, and derived values are reported separately.
- Solar uses the source workbook's configured solar multiplier (or an explicit
  per-record solar multiplier when present). A missing multiplier is not
  defaulted. If a source note says the meter was not read, the calculation is
  unavailable; a zero difference is explicitly ambiguous rather than confirmed
  zero generation.
- The service uses `Decimal` arithmetic and the validation tolerance of
  ₹0.01 / 0.01 kWh for comparisons. Negative register differences retain their
  diagnostic calculations and findings but are excluded from aggregate totals;
  a net grid result is unavailable if either grid channel is invalid.
- Solar calculations with meter-reading continuity mismatches remain visible
  for audit but are excluded from aggregate solar generation. Each affected
  solar record reports its exclusion reason, and the summary counts these
  excluded records.
- Bill component sums are reconciled only when all components are supplied or
  a source note explicitly establishes that a component is not applicable.
  Blank components remain unknown and make that reconciliation incomplete.
  Net payable uses the signed arrears and credits/adjustments exactly as
  supplied; any missing input makes the result incomplete.
- `verified_actual`, `unverified_actual`, `estimated`, `missing`, and `rejected`
  remain distinct. Calculated totals are kept in separate evidence-status
  groups; estimated values are not combined with actuals or upgraded to
  verified. Calculation status is independent of evidence status.
- Existing validation findings are retained alongside calculation-specific
  warnings. Financial-only findings do not suppress grid calculations.

The JSON report includes the source SHA-256, source formula metadata, billing
periods, evidence and validation statuses, source values/formulas, calculated
results, reconciliation differences, unavailable inputs, and findings. The
report is separate from database import previews and approved production model
artifacts.

## Limits

This service reports arithmetic only. It does not interpret tariff slabs,
predict a bill, establish physical meter units beyond the source multiplier,
infer missing values, or assess solar savings. Source values remain
unverified unless independently verified; no calculations change that status.

Focused synthetic tests cover calculations, missing/ambiguous inputs,
reconciliation behavior, evidence separation, and source-file immutability.
