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

## Prediction reliability assessment

The reliability assessment is a separate, deterministic report. From
`backend/`, run:

```bash
python -m app.cli.assess_prediction_reliability
```

By default, it reads
`reports/experimental_monthly_net_consumption.json` and writes
`reports/experimental_monthly_net_consumption_reliability.json`. Use `--input`
and `--output` to select different JSON paths. It does not rerun or change the
forecast algorithms, the original experiment report, or its evaluation CSV.

The assessment reports chronological evaluation count and the existing MAE,
RMSE, and MAPE values; eligible evidence counts by status; calendar-month gaps;
and freshness relative to the latest eligible observation. Fewer than ten
evaluation predictions are `insufficient_evidence`; ten or more make evaluation
metrics available but do not by themselves establish reliability. Freshness
labels (`current`, `one_month_gap`, `stale`, and `very_stale`) are operational
warnings, not statistical guarantees. Missing months remain missing and are
never imputed.

Unverified observations remain distinct from verified actuals and limit the
strength of any assessment. Estimated, missing, and rejected records are not
eligible training observations. The current report has eight chronological
backtest predictions, so its assessment is `insufficient_evidence`. The
assessment does not infer a confidence percentage, accuracy threshold,
statistical significance, weighted reliability score, or prediction range.
Validated prediction intervals are not available: the experiment provides
point predictions and has no validated uncertainty method, and eight backtest
predictions do not establish predictive uncertainty.

`adequate_evidence` is reserved for reports that meet all documented assessment
requirements: at least ten chronological predictions, exclusively verified
eligible observations, complete monthly continuity, current or one-month-gap
freshness, and validated prediction intervals. This label is not an accuracy
guarantee or approval for operational use.

## Retrospective actual-versus-predicted performance tracking

Performance tracking compares the predictions already recorded in the
experiment evaluation CSV with their corresponding eligible actual
observations. From `backend/`, run:

```bash
python -m app.cli.track_prediction_performance
```

By default, the command reads
`reports/experimental_monthly_net_consumption.json` and
`reports/experimental_monthly_net_consumption_evaluation.csv`, then writes
`reports/experimental_monthly_net_consumption_performance.json` and
`reports/experimental_monthly_net_consumption_performance_tracking.csv`.
`--experiment-json`, `--evaluation-csv`, `--performance-json`, and
`--tracking-csv` configure these paths. Defaults are repository-relative, not
dependent on the current working directory. The tracker validates the stored
artifacts and does not rerun or retrain any model.

Mean absolute error (MAE) is the mean absolute difference between predicted
and actual consumption. Root mean squared error (RMSE) is the square root of
the mean squared prediction error and gives larger errors more weight. Mean
absolute percentage error (MAPE) is the mean absolute error divided by actual
consumption, expressed as a percentage; zero actuals are excluded and counted
because a percentage error is undefined for zero. Signed error is predicted
minus actual consumption: positive means overprediction, negative means
underprediction, and zero means an exact prediction. Signed error is not an
accuracy score, and MAPE is not converted into an accuracy percentage.

Exploratory results use comparisons backed by `unverified_actual` observations
and are explicitly labelled exploratory and unverified. They must not be
presented as official performance claims: the source records have not been
independently verified, so apparent agreement may reflect transcription errors
or other evidence uncertainty. Official verified metrics use only
`verified_actual` comparisons, with an identical verified month set for every
model. If none are available, the report states
`insufficient_verified_data` and leaves official metrics unavailable.
Estimated, missing, rejected, and otherwise ineligible records are not included
in either result section.

This report is a retrospective chronological backtest of historical point
predictions, not future operational monitoring. It does not poll meters,
ingest live actuals, trigger alerts, train models, or promote a model. The
current evaluation has only eight predictions, which is too small to establish
robust generalization, seasonal stability, or a reliable operational
performance claim. Calendar gaps, unverified actual records, transcription
uncertainty, and unmodelled drivers such as weather, occupancy, schedules, and
operational changes further limit interpretation. These results do not imply
an accuracy percentage, confidence level, or operational suitability.
