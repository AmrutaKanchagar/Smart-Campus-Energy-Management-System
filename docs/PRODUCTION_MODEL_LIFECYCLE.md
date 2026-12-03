# Production Model Lifecycle

## Purpose and boundary

Production model lifecycle operations are separate from exploratory forecasting,
reliability analysis, and retrospective performance tracking. The production
service uses the same three initial approaches—persistence, a three-observation
moving average, and calendar-month linear regression—but applies a stricter
eligibility gate and records candidates separately from the active model.

The lifecycle is operator-controlled. Importing the service does not train,
promote, or roll back a model. The current workbook contains zero verified
actual observations with an explicit production approval, so production
training is currently blocked. No production model is claimed to exist.

## Evidence, validation, and approval

Only records with evidence status `verified_actual` and validation status
`valid` can be considered. A record must also contain a complete monthly
billing period, valid required import/export readings, meter multiplier and
consumption values, reconciled import/export/net calculations within the
existing tolerance, and no relevant duplicate, overlap, continuity, or
consumption validation finding.

Production approval is separate from spreadsheet evidence labels. An operator
must create an approval manifest entry containing the source reference, an
explicit approval decision, a traceable approver identifier, UTC approval
timestamp, and approval source reference. A spreadsheet label does not grant
approval. Unverified, estimated, missing, rejected, invalid, and unapproved
records are excluded; they are never converted or used as training data.
Exploratory eligibility and exploratory reports are not production inputs.

The initial approval manifest path is
`trained_models/production_data_approvals.json`. The service validates the
manifest and source reference before using approved records. Each manifest
must include a top-level `source_dataset_sha256` matching the exact workbook or
dataset bytes currently being validated. A missing, malformed, or mismatched
hash fails closed and blocks readiness and candidate training. Any source
workbook modification changes its hash; the approval manifest must then be
reviewed and regenerated for that dataset version before training can resume.
The manifest is an operator-controlled input and should be protected and
reviewed according to the campus's data governance procedures.

## Readiness and candidate training

Check readiness without creating registry entries or artifacts:

```bash
cd backend
python -m app.cli.production_model_lifecycle readiness
```

Train and register candidates only when the readiness policy is satisfied:

```bash
python -m app.cli.production_model_lifecycle train-candidate
```

Dataset, approval manifest, registry, and artifact paths can be overridden
with the CLI options shown by `--help`. Defaults are resolved from the
repository root rather than the current working directory.

Initial configurable policy constants require at least 12 approved, verified
monthly observations before evaluation and at least 6 subsequent chronological
holdout predictions. Thus, at least 18 eligible observations are needed for
the initial workflow. These are conservative project policy thresholds, not a
claim of statistical sufficiency. If any requirement is unmet, candidate
training stops before model fitting or artifact creation and reports the
missing requirements. Any already active model is left untouched.

## Evaluation methodology

Candidates are evaluated chronologically using expanding history: each
prediction uses only observations before its target month. The service does
not shuffle records, fill missing calendar months, or impute observations.
Evaluation rows retain month-gap metadata so gaps remain visible.

Each candidate is compared with persistence on the same chronological holdout
months. MAE is the mean absolute prediction error in kWh. RMSE is the square
root of the mean squared error in kWh and gives larger errors more weight.
MAPE is the mean absolute percentage error; zero-actual months are excluded
from MAPE and counted separately. Signed error is predicted minus actual:
positive means overprediction, negative means underprediction, and zero means
an exact prediction. It is not an accuracy score.

Negative consumption predictions are not accepted: a documented safeguard
sets a negative raw prediction to zero and records both the raw value and that
the safeguard was applied. A non-persistence candidate can be considered for
promotion only if it strictly improves both MAE and RMSE over persistence.
Promotion still requires the other configured requirements and explicit
operator approval. Persistence may be considered on its own but also requires
explicit approval before activation.

## Registry and artifacts

The file-based registry defaults to `trained_models/registry.json`; candidate
artifacts are kept under `trained_models/artifacts/`. Registry metadata is
separate from model artifacts. Each model version records its identity,
algorithm and status, UTC creation time, source references and source dataset
SHA-256, training/evaluation periods and counts, MAE/RMSE/MAPE and zero-actual
exclusions, persistence comparison, artifact path and SHA-256 when an
artifact is created, reproducible code/configuration metadata, and promotion
decision details.

Model versions are unique. Registry writes are validated and do not silently
overwrite an existing version. Candidates are registered without being
automatically approved or activated. Source and artifact hashes are checked
before approval or activation. The registry must not contain credentials,
secrets, or personal information.

List and inspect registered candidates with:

```bash
python -m app.cli.production_model_lifecycle list
python -m app.cli.production_model_lifecycle review --version VERSION
```

## Explicit approval, promotion, and rollback

Candidate review and operator approval are separate steps. Approve a candidate
with a traceable operator ID and reason:

```bash
python -m app.cli.production_model_lifecycle approve \
  --version VERSION --approval-id OPERATOR_ID --reason "Review rationale"
```

Promotion requires an approved, valid candidate, successful chronological
evaluation, satisfied minimum counts, an auditable persistence comparison,
valid source/artifact hashes, a reason, and the explicit `--confirm PROMOTE`
flag. Promotion preserves the previous active model version in the registry.
No training or evaluation command promotes a model automatically. For the
first active model, persistence may be promoted as the baseline. Replacing an
active model requires both strictly lower MAE and strictly lower RMSE than the
active model's algorithm, measured on the candidate run's same chronological
holdout months. Active-algorithm metrics are taken from the matching candidate
run; results from different holdout periods are not compared. A blocked
replacement leaves the active model unchanged and records the comparison and
reason in the lifecycle event log.

Rollback restores a previously approved model version after registry metadata
and artifact SHA-256 checks pass. It does not require the current dataset to
match the historical training dataset, so source updates do not prevent
restoring an intact historical model artifact. Candidate approval and
promotion still require the current source dataset to match the candidate's
recorded source hash. Rollback requires an operator ID, reason, and
`--confirm ROLLBACK`; the event preserves the target's historical source
dataset SHA-256 and training source references, and the formerly active
version is preserved in history.

The artifact contains the training observations and source references needed
to reproduce the initial deterministic model configuration. This file-based
lifecycle does not archive a separate copy of the original workbook; after a
source update, the historical workbook itself cannot be revalidated unless an
external data archive retained it. Rollback relies on validated registry
metadata and the artifact hash, not a rewrite of historical source hashes.

```bash
python -m app.cli.production_model_lifecycle rollback \
  --version VERSION --operator-id OPERATOR_ID \
  --reason "Rollback rationale" --confirm ROLLBACK
```

Invalid version IDs, corrupted artifacts, invalid state transitions, and
unmet policy requirements are rejected rather than silently repaired.

## Current limitation and future workflow

There are currently zero verified actual records with production approval.
Readiness therefore reports training as blocked, and no candidate or production
artifact should be generated from the current data. Historical experimental
outputs are not substitutes for verified and explicitly approved bills.

When verified monthly bills become available, the authorized workflow is:

1. Validate source records and resolve all relevant findings.
2. Independently verify the evidence and record an explicit, traceable
   production approval in the approval manifest.
3. Check readiness and confirm training and chronological holdout minimums.
4. Train candidates, review their evaluations, and compare them with
   persistence.
5. Have an operator explicitly approve and promote a qualifying candidate.
6. Monitor operational forecasts separately and retain an auditable rollback
   path.

Retrospective backtesting and candidate evaluation are not live production
monitoring. This lifecycle does not implement automatic retraining on upload,
live forecast monitoring, or database persistence.
