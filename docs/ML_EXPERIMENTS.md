# Experimental ML Forecasts

The monthly net grid consumption experiment is intentionally separate from
approved production models and database import. It reads the workbook through
the existing read-only `read_dataset()` and `validate_dataset()` services, and
uses only records marked `exploratory_training_eligible`. It does not update
eligibility rules, write to the database, save a serialized model, promote a
production model, or run automatically.

## Run the experiment

From `backend/`:

```bash
python -m app.ml.experimental_monthly_forecast
```

The explicit command writes:

- `reports/experimental_monthly_net_consumption.json`
- `reports/experimental_monthly_net_consumption_evaluation.csv`

The source workbook is read without modification. The command can take
`--input`, `--report`, `--evaluation-csv`, and
`--initial-training-window` arguments. The default initial window is ten
observations; it is not a hardcoded dataset size.

## Dataset and feature policy

The target is the source `Net Consumption (kWh)`. Before using it, the pipeline
checks that it equals import minus export within the same `TOLERANCE` used by
dataset validation. Values are parsed as `Decimal` and rounded only for
machine-readable display, avoiding spreadsheet floating-point artifacts.

The present workbook yields eligible unverified actual records only. Estimated,
missing, rejected, and otherwise ineligible records are not included. The
experiment preserves source billing-period dates and reports calendar months
without eligible observations; it never creates rows or fills gaps. Regression
uses the actual calendar-month index. The moving-average baseline uses the last
three available eligible observations, which are observations rather than
assumed consecutive calendar months. Neither solar generation nor bill
amounts are predictors.

## Chronological evaluation and selection

Evaluation is expanding-window and chronological. Each prediction is made using
earlier eligible observations only, after the configured initial training
window. The CSV records each actual forecast month, the calendar-month distance
from the previous eligible observation, the source reference, the actual
target, and predictions from:

1. Persistence (the last earlier eligible target).
2. The mean of the last three earlier eligible observations.
3. Ordinary least-squares regression using calendar-month index only.

The JSON report includes MAE, RMSE, and MAPE where actual targets are nonzero.
Zero actuals are excluded from MAPE and counted; MAPE is null if it is
undefined for every evaluated target. Metrics are test-window metrics, not
training accuracy.

Persistence is retained unless an alternative has at least ten chronological
evaluation predictions and strictly improves both MAE and RMSE over
persistence. This conservative rule prevents a small holdout from being
presented as reliable evidence of superiority. The selected approach is refit
on all eligible observations only for the explicitly requested experimental
November 2026 forecast.

## Limitations and production boundary

The source bills are not verified against originals. There are few eligible
observations, gaps in the calendar, possible transcription uncertainty, and
structural changes such as tariff or campus-operation changes. The models do
not include weather, occupancy, schedules, or external drivers, and no
prediction intervals are estimated. Chronological comparisons on this small
dataset cannot establish robust performance or generalization.

The report and CSV are experimental analysis outputs, not approved model
artifacts. No model is written to `trained_models/`; `model_training_records`
and database eligibility retain their separate existing meanings. The
experimental forecast must not be used for operational decisions.
