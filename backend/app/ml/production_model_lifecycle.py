"""Controlled production candidate training, registry, promotion, and rollback."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, DecimalException, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from app.ml.experimental_monthly_forecast import (
    LINEAR_REGRESSION,
    MODEL_NAMES,
    MOVING_AVERAGE,
    PERSISTENCE,
    Observation,
    _month_index,
    _predict,
)
from app.services.dataset_ingestion import read_dataset
from app.services.dataset_validation import (
    TOLERANCE,
    ValidatedRecord,
    _field_decimal,
    validate_dataset,
)

MINIMUM_TRAINING_OBSERVATIONS = 12
MINIMUM_EVALUATION_PREDICTIONS = 6
REGISTRY_SCHEMA_VERSION = 1
LIFECYCLE_CODE_VERSION = "production-monthly-model-lifecycle-v1"
OUTPUT_QUANTUM = Decimal("0.01")
APPROVER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
ALLOWED_MODEL_STATUSES = {
    "candidate",
    "approved",
    "active",
    "rejected",
    "archived",
}
ALGORITHMS = {
    PERSISTENCE: "most_recent_verified_observation",
    MOVING_AVERAGE: "mean_of_last_three_verified_observations",
    LINEAR_REGRESSION: "ordinary_least_squares_on_calendar_month_index",
}
RELEVANT_VALIDATION_FINDINGS = {
    "invalid_date",
    "invalid_billing_period",
    "invalid_monthly_period",
    "duplicate_billing_period",
    "overlapping_billing_periods",
    "meter_reading_continuity_mismatch",
    "invalid_numeric_value",
    "missing_required_value",
    "negative_register_reading",
    "invalid_meter_multiplier",
    "negative_consumption",
    "negative_net_grid_consumption",
    "cumulative_reading_decreased",
    "missing_meter_multiplier",
    "consumption_calculation_mismatch",
    "net_consumption_mismatch",
}
REQUIRED_PRODUCTION_NUMERIC_FIELDS = (
    "Import Rdg - Present",
    "Import Rdg - Previous",
    "Export Rdg - Present",
    "Export Rdg - Previous",
    "Meter Constant",
    "Import Units (kWh)",
    "Export Units (kWh)",
    "Net Consumption (kWh)",
)
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATASET = (
    REPOSITORY_ROOT / "dataset/raw/Electricity_Bills_Jan2025_Oct2026.xlsx"
)
DEFAULT_APPROVAL_MANIFEST = (
    REPOSITORY_ROOT / "trained_models/production_data_approvals.json"
)
DEFAULT_REGISTRY = REPOSITORY_ROOT / "trained_models/registry.json"
DEFAULT_ARTIFACT_DIRECTORY = REPOSITORY_ROOT / "trained_models/artifacts"


class ProductionTrainingBlocked(ValueError):
    """Raised when production candidate training policy is not satisfied."""

    def __init__(self, readiness: dict[str, Any]) -> None:
        self.readiness = readiness
        super().__init__("; ".join(readiness["missing_requirements"]))


@dataclass(frozen=True, slots=True)
class ProductionObservation:
    period_start: date
    net_consumption_kwh: Decimal
    source_reference: str

    @property
    def month_index(self) -> int:
        return _month_index(self.period_start)


def _next_month(month_start: date) -> date:
    if month_start.month == 12:
        return date(month_start.year + 1, 1, 1)
    return date(month_start.year, month_start.month + 1, 1)


def _round_metric(value: Decimal | None) -> float | None:
    if value is None:
        return None
    try:
        rounded = value.quantize(OUTPUT_QUANTUM, rounding=ROUND_HALF_UP)
    except DecimalException as exc:
        raise ValueError("Performance metric is outside the supported numeric range") from exc
    if not rounded.is_finite():
        raise ValueError("Performance metric is not finite")
    return float(rounded)


def _utc_timestamp(value: datetime | None = None) -> str:
    instant = value or datetime.now(timezone.utc)
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError("Lifecycle timestamps must be timezone-aware UTC values")
    if instant.utcoffset() != timedelta(0):
        raise ValueError("Lifecycle timestamps must use UTC")
    return instant.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def _validate_utc_timestamp(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be an ISO-8601 UTC timestamp")
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 UTC timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise ValueError(f"{field} must include a UTC timezone")
    return _utc_timestamp(parsed)


def _validate_operator_id(value: Any, field: str) -> str:
    if not isinstance(value, str) or not APPROVER_ID_PATTERN.fullmatch(value):
        raise ValueError(
            f"{field} must be an opaque non-personal operator identifier"
        )
    return value


def _nonempty_string(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_approval_manifest(
    path: str | Path | None,
    expected_source_dataset_sha256: str,
) -> tuple[dict[str, dict[str, str]], bool, str | None]:
    if path is None or not Path(path).is_file():
        return {}, False, "Production data approval manifest is unavailable."
    manifest_path = Path(path)
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"Unable to read data approval manifest {manifest_path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Data approval manifest {manifest_path} is not valid JSON: {exc.msg}"
        ) from exc
    if not isinstance(payload, dict):
        raise ValueError("Data approval manifest must contain a JSON object")
    source_hash = payload.get("source_dataset_sha256")
    if source_hash is None:
        return {}, True, "Approval manifest is missing source_dataset_sha256."
    if not isinstance(source_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", source_hash):
        return {}, True, "Approval manifest source_dataset_sha256 is malformed."
    if source_hash != expected_source_dataset_sha256:
        return (
            {},
            True,
            "Approval manifest source_dataset_sha256 does not match the current "
            "dataset SHA-256.",
        )
    if not isinstance(payload.get("approvals"), list):
        raise ValueError("Data approval manifest must contain an approvals list")

    approvals: dict[str, dict[str, str]] = {}
    for index, raw_item in enumerate(payload["approvals"]):
        field = f"approvals[{index}]"
        if not isinstance(raw_item, dict):
            raise ValueError(f"{field} must be a JSON object")
        record_reference = _nonempty_string(
            raw_item.get("record_source_reference"),
            f"{field}.record_source_reference",
        )
        if record_reference in approvals:
            raise ValueError(
                f"Data approval manifest has duplicate record reference "
                f"{record_reference!r}"
            )
        decision = raw_item.get("decision")
        if not isinstance(decision, str) or decision not in {"approved", "rejected"}:
            raise ValueError(f"{field}.decision must be approved or rejected")
        approvals[record_reference] = {
            "decision": decision,
            "approver_id": _validate_operator_id(
                raw_item.get("approver_id"), f"{field}.approver_id"
            ),
            "approved_at": _validate_utc_timestamp(
                raw_item.get("approved_at"), f"{field}.approved_at"
            ),
            "approval_source_reference": _nonempty_string(
                raw_item.get("approval_source_reference"),
                f"{field}.approval_source_reference",
            ),
        }
    return approvals, True, None


def _record_production_exclusions(
    record: ValidatedRecord,
    approval: dict[str, str] | None,
    duplicate_references: set[str],
    continuity_references: set[str],
) -> list[str]:
    reasons: list[str] = []

    def exclude(reason: str) -> None:
        if reason not in reasons:
            reasons.append(reason)

    if record.evidence_status != "verified_actual":
        exclude(f"evidence_status_{record.evidence_status}")
    if record.validation_status != "valid":
        exclude(f"validation_status_{record.validation_status}")

    if record.period_start is None or record.period_end is None:
        exclude("incomplete_or_invalid_billing_period")
    elif (
        record.period_start.day != 1
        or record.period_end != _next_month(record.period_start)
    ):
        exclude("billing_period_is_not_one_complete_calendar_month")

    values: dict[str, Decimal] = {}
    for field in REQUIRED_PRODUCTION_NUMERIC_FIELDS:
        value = _field_decimal(record.source, field)
        if value is None or not value.is_finite():
            exclude(f"missing_or_invalid_numeric_value:{field}")
        else:
            values[field] = value
    for field in (
        "Import Rdg - Present",
        "Import Rdg - Previous",
        "Export Rdg - Present",
        "Export Rdg - Previous",
        "Import Units (kWh)",
        "Export Units (kWh)",
        "Net Consumption (kWh)",
    ):
        if field in values and values[field] < 0:
            exclude(f"negative_value:{field}")
    if "Meter Constant" in values and values["Meter Constant"] <= 0:
        exclude("invalid_meter_multiplier")

    required_findings = {
        finding.code
        for finding in record.findings
        if finding.code in RELEVANT_VALIDATION_FINDINGS
    }
    for code in sorted(required_findings):
        exclude(f"validation_finding:{code}")
    if record.source.source_reference in duplicate_references:
        exclude("duplicate_billing_period")
    if record.source.source_reference in continuity_references:
        exclude("meter_reading_continuity_mismatch")

    import_fields = (
        "Import Rdg - Previous",
        "Import Rdg - Present",
        "Export Rdg - Previous",
        "Export Rdg - Present",
        "Meter Constant",
        "Import Units (kWh)",
        "Export Units (kWh)",
        "Net Consumption (kWh)",
    )
    if all(field in values for field in import_fields):
        import_delta = (
            values["Import Rdg - Present"] - values["Import Rdg - Previous"]
        ) * values["Meter Constant"]
        export_delta = (
            values["Export Rdg - Present"] - values["Export Rdg - Previous"]
        ) * values["Meter Constant"]
        if import_delta < 0 or export_delta < 0:
            exclude("cumulative_reading_decreased")
        if abs(import_delta - values["Import Units (kWh)"]) > TOLERANCE:
            exclude("import_units_do_not_reconcile_with_readings")
        if abs(export_delta - values["Export Units (kWh)"]) > TOLERANCE:
            exclude("export_units_do_not_reconcile_with_readings")
        if (
            abs(
                values["Net Consumption (kWh)"]
                - (
                    values["Import Units (kWh)"]
                    - values["Export Units (kWh)"]
                )
            )
            > TOLERANCE
        ):
            exclude("net_consumption_does_not_reconcile")

    if approval is None:
        exclude("missing_explicit_production_approval")
    elif approval["decision"] != "approved":
        exclude("production_approval_rejected")
    return reasons


def _eligible_production_observations(
    validation_report: Any,
    approvals: dict[str, dict[str, str]],
) -> tuple[list[ProductionObservation], list[dict[str, Any]], dict[str, int]]:
    source_references = {
        record.source.source_reference for record in validation_report.records
    }
    unknown_approvals = sorted(set(approvals) - source_references)
    if unknown_approvals:
        raise ValueError(
            "Data approval manifest contains unknown source references: "
            + ", ".join(unknown_approvals)
        )

    duplicate_references = {
        item["source_reference"]
        for item in validation_report.duplicate_records
        if isinstance(item.get("source_reference"), str)
    }
    continuity_references = {
        finding.source_reference
        for finding in validation_report.meter_continuity_warnings
        if finding.source_reference is not None
    }
    observations: list[ProductionObservation] = []
    exclusions: list[dict[str, Any]] = []
    evidence_counts: dict[str, int] = {}
    for record in validation_report.records:
        evidence_counts[record.evidence_status] = (
            evidence_counts.get(record.evidence_status, 0) + 1
        )
        approval = approvals.get(record.source.source_reference)
        reasons = _record_production_exclusions(
            record,
            approval,
            duplicate_references,
            continuity_references,
        )
        if reasons:
            exclusions.append(
                {
                    "source_reference": record.source.source_reference,
                    "evidence_status": record.evidence_status,
                    "validation_status": record.validation_status,
                    "reasons": reasons,
                }
            )
            continue
        if record.period_start is None:
            raise ValueError("Eligible production observation has no billing start")
        net = _field_decimal(record.source, "Net Consumption (kWh)")
        if net is None:
            raise ValueError("Eligible production observation has no net consumption")
        observations.append(
            ProductionObservation(
                period_start=record.period_start,
                net_consumption_kwh=net,
                source_reference=record.source.source_reference,
            )
        )
    observations.sort(key=lambda item: item.period_start)
    months = [item.period_start for item in observations]
    if len(months) != len(set(months)):
        raise ValueError("Approved production data has duplicate calendar months")
    return observations, exclusions, evidence_counts


def _read_validated_source(
    dataset_path: str | Path,
    approval_manifest_path: str | Path | None,
) -> tuple[
    Any,
    list[ProductionObservation],
    list[dict[str, Any]],
    dict[str, int],
    bool,
    str | None,
]:
    dataset = read_dataset(dataset_path)
    report = validate_dataset(dataset)
    current_source_hash = _sha256_file(Path(dataset_path))
    if current_source_hash != report.source_sha256:
        raise ValueError("Source dataset changed while it was being validated")
    approvals, manifest_present, manifest_error = _read_approval_manifest(
        approval_manifest_path, current_source_hash
    )
    observations, exclusions, evidence_counts = _eligible_production_observations(
        report, approvals
    )
    return (
        report,
        observations,
        exclusions,
        evidence_counts,
        manifest_present,
        manifest_error,
    )


def _readiness_payload(
    validation_report: Any,
    observations: list[ProductionObservation],
    exclusions: list[dict[str, Any]],
    evidence_counts: dict[str, int],
    approval_manifest_present: bool,
    approval_manifest_error: str | None,
) -> dict[str, Any]:
    observation_count = len(observations)
    initial_training_count = min(
        observation_count, MINIMUM_TRAINING_OBSERVATIONS
    )
    evaluation_count = max(0, observation_count - MINIMUM_TRAINING_OBSERVATIONS)
    missing_requirements: list[str] = []
    if evidence_counts.get("verified_actual", 0) == 0:
        missing_requirements.append(
            "The source contains no verified_actual observations."
        )
    if observation_count == 0:
        missing_requirements.append(
            "No records have both verified_actual evidence and explicit production approval."
        )
    if observation_count < MINIMUM_TRAINING_OBSERVATIONS:
        missing_requirements.append(
            f"At least {MINIMUM_TRAINING_OBSERVATIONS} approved verified observations "
            f"are required for the initial training window; {observation_count} are available."
        )
    if evaluation_count < MINIMUM_EVALUATION_PREDICTIONS:
        missing_requirements.append(
            f"At least {MINIMUM_EVALUATION_PREDICTIONS} chronological holdout predictions "
            f"are required after the {MINIMUM_TRAINING_OBSERVATIONS}-observation "
            f"training window; {evaluation_count} are available."
        )
    if observation_count and not approval_manifest_present:
        missing_requirements.append(
            "An explicit production data approval manifest is unavailable."
        )
    if approval_manifest_error is not None:
        missing_requirements.append(approval_manifest_error)
    return {
        "status": "ready" if not missing_requirements else "blocked",
        "can_train_candidates": not missing_requirements,
        "source_dataset_sha256": validation_report.source_sha256,
        "source_dataset_name": Path(validation_report.source_path).name,
        "verified_actual_record_count": evidence_counts.get("verified_actual", 0),
        "approved_verified_observation_count": observation_count,
        "initial_training_observation_count": initial_training_count,
        "chronological_holdout_prediction_count": evaluation_count,
        "minimum_policy": {
            "minimum_training_observations": MINIMUM_TRAINING_OBSERVATIONS,
            "minimum_evaluation_predictions": MINIMUM_EVALUATION_PREDICTIONS,
            "chronological_evaluation": True,
            "random_split": False,
            "calendar_month_imputation": False,
        },
        "approval_manifest_present": approval_manifest_present,
        "missing_requirements": missing_requirements,
        "excluded_record_count": len(exclusions),
        "excluded_records": exclusions,
    }


def check_production_readiness(
    dataset_path: str | Path = DEFAULT_DATASET,
    approval_manifest_path: str | Path | None = DEFAULT_APPROVAL_MANIFEST,
) -> dict[str, Any]:
    """Validate production evidence and approvals without writing any files."""
    report, observations, exclusions, counts, manifest_present, manifest_error = (
        _read_validated_source(dataset_path, approval_manifest_path)
    )
    return _readiness_payload(
        report, observations, exclusions, counts, manifest_present, manifest_error
    )


def _as_forecast_observation(item: ProductionObservation) -> Observation:
    return Observation(
        period_start=item.period_start,
        month_index=item.month_index,
        net_consumption_kwh=item.net_consumption_kwh,
        source_reference=item.source_reference,
        evidence_status="verified_actual",
    )


def _safe_predictions(
    history: list[ProductionObservation], target_month_index: int
) -> dict[str, dict[str, Decimal | bool]]:
    raw = _predict(
        [_as_forecast_observation(item) for item in history],
        target_month_index,
    )
    predictions: dict[str, dict[str, Decimal | bool]] = {}
    for model_name in MODEL_NAMES:
        raw_prediction = raw[model_name]
        safeguard_applied = raw_prediction < 0
        prediction = Decimal(0) if safeguard_applied else raw_prediction
        predictions[model_name] = {
            "raw_prediction": raw_prediction,
            "prediction": prediction,
            "safeguard_applied": safeguard_applied,
        }
    return predictions


def _chronological_evaluate(
    observations: list[ProductionObservation],
) -> list[dict[str, Any]]:
    if len(observations) <= MINIMUM_TRAINING_OBSERVATIONS:
        return []
    rows: list[dict[str, Any]] = []
    for index in range(MINIMUM_TRAINING_OBSERVATIONS, len(observations)):
        target = observations[index]
        history = observations[:index]
        predictions = _safe_predictions(history, target.month_index)
        rows.append(
            {
                "month": target.period_start.strftime("%Y-%m"),
                "actual_kwh": target.net_consumption_kwh,
                "source_reference": target.source_reference,
                "months_since_previous_observation": (
                    target.month_index - history[-1].month_index
                ),
                "training_observation_count": len(history),
                "last_training_month": history[-1].period_start.strftime("%Y-%m"),
                "predictions": predictions,
            }
        )
    return rows


def _calculate_metrics(
    evaluation_rows: list[dict[str, Any]], model_name: str
) -> dict[str, Any]:
    errors = [
        row["predictions"][model_name]["prediction"] - row["actual_kwh"]
        for row in evaluation_rows
    ]
    absolute_errors = [abs(error) for error in errors]
    count = len(errors)
    if count == 0:
        return {
            "evaluated_prediction_count": 0,
            "mae_kwh": None,
            "rmse_kwh": None,
            "mape_percent": None,
            "zero_actuals_excluded_from_mape": 0,
            "mean_signed_error_kwh": None,
            "overprediction_count": 0,
            "underprediction_count": 0,
            "exact_prediction_count": 0,
            "nonnegative_safeguard_applied_count": 0,
        }
    try:
        mae = sum(absolute_errors, Decimal(0)) / Decimal(count)
        rmse = (
            sum((error**2 for error in errors), Decimal(0)) / Decimal(count)
        ).sqrt()
        percentage_errors = [
            absolute_error / row["actual_kwh"] * Decimal(100)
            for row, absolute_error in zip(evaluation_rows, absolute_errors)
            if row["actual_kwh"] != 0
        ]
        mape = (
            sum(percentage_errors, Decimal(0)) / Decimal(len(percentage_errors))
            if percentage_errors
            else None
        )
        mean_signed_error = sum(errors, Decimal(0)) / Decimal(count)
    except DecimalException as exc:
        raise ValueError("Unable to calculate finite candidate metrics") from exc
    return {
        "evaluated_prediction_count": count,
        "mae_kwh": _round_metric(mae),
        "rmse_kwh": _round_metric(rmse),
        "mape_percent": _round_metric(mape),
        "zero_actuals_excluded_from_mape": count - len(percentage_errors),
        "mean_signed_error_kwh": _round_metric(mean_signed_error),
        "overprediction_count": sum(error > 0 for error in errors),
        "underprediction_count": sum(error < 0 for error in errors),
        "exact_prediction_count": sum(error == 0 for error in errors),
        "nonnegative_safeguard_applied_count": sum(
            bool(row["predictions"][model_name]["safeguard_applied"])
            for row in evaluation_rows
        ),
    }


def _evaluation_for_registry(
    rows: list[dict[str, Any]], model_name: str
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for row in rows:
        item = row["predictions"][model_name]
        result.append(
            {
                "month": row["month"],
                "actual_kwh": _round_metric(row["actual_kwh"]),
                "predicted_kwh": _round_metric(item["prediction"]),
                "raw_predicted_kwh": _round_metric(item["raw_prediction"]),
                "signed_error_kwh": _round_metric(
                    item["prediction"] - row["actual_kwh"]
                ),
                "nonnegative_safeguard_applied": item["safeguard_applied"],
                "months_since_previous_observation": (
                    row["months_since_previous_observation"]
                ),
                "training_observation_count": row["training_observation_count"],
                "last_training_month": row["last_training_month"],
                "source_reference": row["source_reference"],
            }
        )
    return result


def _comparison_to_persistence(
    model_name: str,
    metrics: dict[str, Any],
    persistence_metrics: dict[str, Any],
) -> dict[str, Any]:
    mae_improvement = (
        persistence_metrics["mae_kwh"] - metrics["mae_kwh"]
        if metrics["mae_kwh"] is not None
        and persistence_metrics["mae_kwh"] is not None
        else None
    )
    rmse_improvement = (
        persistence_metrics["rmse_kwh"] - metrics["rmse_kwh"]
        if metrics["rmse_kwh"] is not None
        and persistence_metrics["rmse_kwh"] is not None
        else None
    )
    improves_both = bool(
        mae_improvement is not None
        and rmse_improvement is not None
        and mae_improvement > 0
        and rmse_improvement > 0
    )
    return {
        "persistence_metrics": persistence_metrics,
        "mae_improvement_over_persistence_kwh": mae_improvement,
        "rmse_improvement_over_persistence_kwh": rmse_improvement,
        "improves_both_mae_and_rmse": improves_both,
        "acceptable_candidate": model_name == PERSISTENCE or improves_both,
    }


def _new_registry() -> dict[str, Any]:
    return {
        "schema_version": REGISTRY_SCHEMA_VERSION,
        "active_model_version": None,
        "models": [],
        "lifecycle_events": [],
    }


def _registry_number(value: Any, field: str, *, nullable: bool = False) -> float | None:
    if nullable and value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite number")
    try:
        finite = math.isfinite(value)
    except OverflowError as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if not finite:
        raise ValueError(f"{field} must be a finite number")
    return float(value)


def _validate_registry_metrics(metrics: Any, field: str) -> None:
    required = {
        "evaluated_prediction_count",
        "mae_kwh",
        "rmse_kwh",
        "mape_percent",
        "zero_actuals_excluded_from_mape",
        "mean_signed_error_kwh",
        "overprediction_count",
        "underprediction_count",
        "exact_prediction_count",
        "nonnegative_safeguard_applied_count",
    }
    if not isinstance(metrics, dict) or required - set(metrics):
        raise ValueError(f"{field} is missing required metric fields")
    for metric in (
        "mae_kwh",
        "rmse_kwh",
        "mape_percent",
        "mean_signed_error_kwh",
    ):
        _registry_number(metrics[metric], f"{field}.{metric}", nullable=True)
    if metrics["mae_kwh"] is not None and metrics["mae_kwh"] < 0:
        raise ValueError(f"{field}.mae_kwh cannot be negative")
    if metrics["rmse_kwh"] is not None and metrics["rmse_kwh"] < 0:
        raise ValueError(f"{field}.rmse_kwh cannot be negative")
    if metrics["mape_percent"] is not None and metrics["mape_percent"] < 0:
        raise ValueError(f"{field}.mape_percent cannot be negative")
    for count_field in required - {
        "mae_kwh",
        "rmse_kwh",
        "mape_percent",
        "mean_signed_error_kwh",
    }:
        value = metrics[count_field]
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{field}.{count_field} must be a nonnegative integer")
    evaluated = metrics["evaluated_prediction_count"]
    if (
        metrics["overprediction_count"]
        + metrics["underprediction_count"]
        + metrics["exact_prediction_count"]
        != evaluated
    ):
        raise ValueError(f"{field} error counts do not match evaluated predictions")
    if (
        metrics["zero_actuals_excluded_from_mape"] > evaluated
        or metrics["nonnegative_safeguard_applied_count"] > evaluated
    ):
        raise ValueError(f"{field} exclusion or safeguard count exceeds predictions")


def _validate_registry(registry: Any) -> dict[str, Any]:
    if not isinstance(registry, dict):
        raise ValueError("Model registry must contain a JSON object")
    if registry.get("schema_version") != REGISTRY_SCHEMA_VERSION:
        raise ValueError("Unsupported or missing model registry schema_version")
    if not isinstance(registry.get("models"), list):
        raise ValueError("Model registry models must be a list")
    if not isinstance(registry.get("lifecycle_events"), list):
        raise ValueError("Model registry lifecycle_events must be a list")
    active_version = registry.get("active_model_version")
    if active_version is not None and not isinstance(active_version, str):
        raise ValueError("active_model_version must be a model version or null")

    versions: set[str] = set()
    active_entries: list[dict[str, Any]] = []
    required_fields = {
        "model_version",
        "model_name",
        "algorithm",
        "status",
        "created_at_utc",
        "training_dataset_source_references",
        "source_dataset_sha256",
        "source_dataset_name",
        "training_observation_count",
        "training_period_start",
        "training_period_end",
        "evaluation_observation_count",
        "metrics",
        "persistence_baseline_comparison",
        "evaluation_predictions",
        "model_artifact_path",
        "model_artifact_sha256",
        "training_configuration",
        "promotion_decision",
        "approval_identifier",
        "approval_timestamp_utc",
    }
    for index, entry in enumerate(registry["models"]):
        if not isinstance(entry, dict):
            raise ValueError(f"Model registry models[{index}] must be an object")
        missing = required_fields - set(entry)
        if missing:
            raise ValueError(
                f"Model registry models[{index}] is missing fields: "
                + ", ".join(sorted(missing))
            )
        version = entry["model_version"]
        if not isinstance(version, str) or not version:
            raise ValueError(f"Model registry models[{index}].model_version is invalid")
        if version in versions:
            raise ValueError(f"Duplicate model version in registry: {version}")
        versions.add(version)
        if not isinstance(entry["model_name"], str) or entry["model_name"] not in MODEL_NAMES:
            raise ValueError(f"Model registry has unsupported model {entry['model_name']!r}")
        if not re.fullmatch(
            rf"{re.escape(entry['model_name'])}-v[0-9]{{4,}}", version
        ):
            raise ValueError(f"Model registry version format is invalid: {version}")
        if entry["algorithm"] != ALGORITHMS[entry["model_name"]]:
            raise ValueError(f"Model registry algorithm mismatch for {version}")
        if (
            not isinstance(entry["status"], str)
            or entry["status"] not in ALLOWED_MODEL_STATUSES
        ):
            raise ValueError(f"Model registry status is invalid for {version}")
        _validate_utc_timestamp(entry["created_at_utc"], f"{version}.created_at_utc")
        for field in ("training_observation_count", "evaluation_observation_count"):
            value = entry[field]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{version}.{field} must be a nonnegative integer")
        if entry["training_observation_count"] < MINIMUM_TRAINING_OBSERVATIONS:
            raise ValueError(f"{version} does not meet minimum training observations")
        if entry["evaluation_observation_count"] < MINIMUM_EVALUATION_PREDICTIONS:
            raise ValueError(f"{version} does not meet minimum evaluation predictions")
        source_references = entry["training_dataset_source_references"]
        if (
            not isinstance(source_references, list)
            or len(source_references) != entry["training_observation_count"]
            or any(not isinstance(item, str) or not item.strip() for item in source_references)
            or len(source_references) != len(set(source_references))
        ):
            raise ValueError(f"{version}.training_dataset_source_references is invalid")
        for field in ("source_dataset_sha256", "model_artifact_sha256"):
            if not isinstance(entry[field], str) or not re.fullmatch(
                r"[0-9a-f]{64}", entry[field]
            ):
                raise ValueError(f"{version}.{field} must be a SHA-256 hex digest")
        _nonempty_string(entry["source_dataset_name"], f"{version}.source_dataset_name")
        _nonempty_string(entry["model_artifact_path"], f"{version}.model_artifact_path")
        for field in ("training_period_start", "training_period_end"):
            if not isinstance(entry[field], str) or not re.fullmatch(
                r"\d{4}-(0[1-9]|1[0-2])", entry[field]
            ):
                raise ValueError(f"{version}.{field} must use YYYY-MM format")
        if entry["training_period_start"] > entry["training_period_end"]:
            raise ValueError(f"{version} has an invalid training period")
        _validate_registry_metrics(entry["metrics"], f"{version}.metrics")
        if (
            entry["metrics"]["evaluated_prediction_count"]
            != entry["evaluation_observation_count"]
        ):
            raise ValueError(f"{version} metrics count does not match evaluation count")
        comparison = entry["persistence_baseline_comparison"]
        if not isinstance(comparison, dict):
            raise ValueError(f"{version}.persistence_baseline_comparison is invalid")
        _validate_registry_metrics(
            comparison.get("persistence_metrics"),
            f"{version}.persistence_baseline_comparison.persistence_metrics",
        )
        for field in (
            "mae_improvement_over_persistence_kwh",
            "rmse_improvement_over_persistence_kwh",
        ):
            _registry_number(comparison.get(field), f"{version}.{field}", nullable=True)
        if not isinstance(comparison.get("improves_both_mae_and_rmse"), bool) or not isinstance(
            comparison.get("acceptable_candidate"), bool
        ):
            raise ValueError(f"{version}.persistence_baseline_comparison flags are invalid")
        predictions = entry["evaluation_predictions"]
        if (
            not isinstance(predictions, list)
            or len(predictions) != entry["evaluation_observation_count"]
        ):
            raise ValueError(f"{version}.evaluation_predictions count is invalid")
        previous_month = ""
        previous_month_index: int | None = None
        for prediction_index, prediction in enumerate(predictions):
            prediction_field = f"{version}.evaluation_predictions[{prediction_index}]"
            if not isinstance(prediction, dict):
                raise ValueError(f"{prediction_field} must be an object")
            month = prediction.get("month")
            if not isinstance(month, str) or not re.fullmatch(
                r"\d{4}-(0[1-9]|1[0-2])", month
            ):
                raise ValueError(f"{prediction_field}.month must use YYYY-MM format")
            if month <= previous_month:
                raise ValueError(f"{version} evaluation months are not chronological")
            previous_month = month
            month_year, month_number = (int(part) for part in month.split("-"))
            month_index = _month_index(date(month_year, month_number, 1))
            for field in (
                "actual_kwh",
                "predicted_kwh",
                "raw_predicted_kwh",
                "signed_error_kwh",
            ):
                _registry_number(prediction.get(field), f"{prediction_field}.{field}")
            if prediction["actual_kwh"] < 0 or prediction["predicted_kwh"] < 0:
                raise ValueError(f"{prediction_field} contains negative consumption")
            if not isinstance(prediction.get("nonnegative_safeguard_applied"), bool):
                raise ValueError(f"{prediction_field}.nonnegative_safeguard_applied is invalid")
            if (
                isinstance(prediction.get("months_since_previous_observation"), bool)
                or not isinstance(prediction.get("months_since_previous_observation"), int)
                or prediction["months_since_previous_observation"] < 1
            ):
                raise ValueError(f"{prediction_field} has invalid month-gap metadata")
            if (
                isinstance(prediction.get("training_observation_count"), bool)
                or not isinstance(prediction.get("training_observation_count"), int)
                or prediction["training_observation_count"]
                != MINIMUM_TRAINING_OBSERVATIONS + prediction_index
            ):
                raise ValueError(f"{prediction_field} has invalid training-count metadata")
            last_training_month = _nonempty_string(
                prediction.get("last_training_month"),
                f"{prediction_field}.last_training_month",
            )
            if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", last_training_month):
                raise ValueError(f"{prediction_field}.last_training_month is invalid")
            training_year, training_month = (
                int(part) for part in last_training_month.split("-")
            )
            training_month_index = _month_index(
                date(training_year, training_month, 1)
            )
            if training_month_index >= month_index:
                raise ValueError(f"{prediction_field} uses future training data")
            expected_previous_month = (
                previous_month_index
                if previous_month_index is not None
                else training_month_index
            )
            if (
                prediction["months_since_previous_observation"]
                != month_index - expected_previous_month
            ):
                raise ValueError(
                    f"{prediction_field} has inconsistent month-gap metadata"
                )
            if (
                previous_month_index is not None
                and training_month_index != previous_month_index
            ):
                raise ValueError(
                    f"{prediction_field} has inconsistent training history"
                )
            expected_error = round(
                prediction["predicted_kwh"] - prediction["actual_kwh"], 2
            )
            if abs(prediction["signed_error_kwh"] - expected_error) > 0.01:
                raise ValueError(f"{prediction_field} signed error is inconsistent")
            if prediction["nonnegative_safeguard_applied"] != (
                prediction["raw_predicted_kwh"] < 0
                and prediction["predicted_kwh"] == 0
            ):
                raise ValueError(
                    f"{prediction_field} safeguard metadata is inconsistent"
                )
            _nonempty_string(
                prediction.get("source_reference"),
                f"{prediction_field}.source_reference",
            )
            previous_month_index = month_index
        if not isinstance(entry["training_configuration"], dict):
            raise ValueError(f"{version}.training_configuration must be an object")
        decision = entry["promotion_decision"]
        if not isinstance(decision, dict) or not isinstance(decision.get("decision"), str):
            raise ValueError(f"{version}.promotion_decision is invalid")
        _nonempty_string(decision.get("reason"), f"{version}.promotion_decision.reason")
        _validate_utc_timestamp(
            decision.get("decided_at_utc"),
            f"{version}.promotion_decision.decided_at_utc",
        )
        approval_id = entry["approval_identifier"]
        approval_timestamp = entry["approval_timestamp_utc"]
        if entry["status"] in {"approved", "active"}:
            _validate_operator_id(approval_id, f"{version}.approval_identifier")
            _validate_utc_timestamp(
                approval_timestamp, f"{version}.approval_timestamp_utc"
            )
        elif approval_id is not None:
            _validate_operator_id(approval_id, f"{version}.approval_identifier")
        elif approval_timestamp is not None:
            _validate_utc_timestamp(
                approval_timestamp, f"{version}.approval_timestamp_utc"
            )
        if entry["status"] == "active":
            active_entries.append(entry)
    for index, event in enumerate(registry["lifecycle_events"]):
        field = f"lifecycle_events[{index}]"
        if not isinstance(event, dict):
            raise ValueError(f"Model registry {field} must be an object")
        _nonempty_string(event.get("event"), f"{field}.event")
        _nonempty_string(event.get("model_version"), f"{field}.model_version")
        _nonempty_string(event.get("reason"), f"{field}.reason")
        _validate_utc_timestamp(event.get("timestamp_utc"), f"{field}.timestamp_utc")
    if len(active_entries) > 1:
        raise ValueError("Model registry cannot contain multiple active models")
    if active_entries and active_entries[0]["model_version"] != active_version:
        raise ValueError("active_model_version does not match the active registry entry")
    if not active_entries and active_version is not None:
        raise ValueError("active_model_version does not identify an active registry entry")
    return registry


def load_model_registry(path: str | Path = DEFAULT_REGISTRY) -> dict[str, Any]:
    """Load and validate registry metadata without creating a registry file."""
    registry_path = Path(path)
    if not registry_path.exists():
        return _new_registry()
    try:
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"Unable to read model registry {registry_path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Model registry {registry_path} is not valid JSON: {exc.msg}"
        ) from exc
    return _validate_registry(registry)


def _save_registry(path: Path, registry: dict[str, Any]) -> None:
    validated = _validate_registry(registry)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as output:
            temporary_path = Path(output.name)
            output.write(
                json.dumps(
                    validated,
                    indent=2,
                    ensure_ascii=False,
                    sort_keys=True,
                    allow_nan=False,
                )
                + "\n"
            )
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary_path, path)
    except (OSError, TypeError, ValueError) as exc:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise ValueError(f"Unable to update model registry {path}: {exc}") from exc


def _next_version(registry: dict[str, Any], model_name: str) -> str:
    prefix = f"{model_name}-v"
    numbers = []
    for entry in registry["models"]:
        version = entry["model_version"]
        if version.startswith(prefix):
            try:
                numbers.append(int(version[len(prefix) :]))
            except ValueError as exc:
                raise ValueError(f"Invalid existing model version: {version}") from exc
    return f"{prefix}{max(numbers, default=0) + 1:04d}"


def _candidate_is_promotable(entry: dict[str, Any]) -> bool:
    if entry["training_observation_count"] < MINIMUM_TRAINING_OBSERVATIONS:
        return False
    if entry["evaluation_observation_count"] < MINIMUM_EVALUATION_PREDICTIONS:
        return False
    comparison = entry["persistence_baseline_comparison"]
    return (
        entry["model_name"] == PERSISTENCE
        or comparison.get("improves_both_mae_and_rmse") is True
    )


def _find_model(registry: dict[str, Any], model_version: str) -> dict[str, Any]:
    for entry in registry["models"]:
        if entry["model_version"] == model_version:
            return entry
    raise ValueError(f"Unknown model version: {model_version}")


def _artifact_path(registry_path: Path, entry: dict[str, Any]) -> Path:
    artifact_relative_path = entry["model_artifact_path"]
    if not isinstance(artifact_relative_path, str) or not artifact_relative_path:
        raise ValueError("Registry model artifact path is invalid")
    root = registry_path.resolve().parent
    artifact = (root / artifact_relative_path).resolve()
    if not artifact.is_relative_to(root):
        raise ValueError("Registry model artifact path escapes the registry directory")
    return artifact


def _verify_artifact_integrity(
    entry: dict[str, Any],
    registry_path: str | Path,
) -> None:
    registry_file = Path(registry_path)
    artifact = _artifact_path(registry_file, entry)
    if not artifact.is_file():
        raise ValueError(f"Model artifact does not exist: {artifact}")
    if _sha256_file(artifact) != entry["model_artifact_sha256"]:
        raise ValueError(f"Model artifact SHA-256 mismatch for {entry['model_version']}")
    try:
        artifact_payload = json.loads(artifact.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(
            f"Model artifact for {entry['model_version']} is not valid JSON"
        ) from exc
    if (
        not isinstance(artifact_payload, dict)
        or artifact_payload.get("model_version") != entry["model_version"]
        or artifact_payload.get("model_name") != entry["model_name"]
        or artifact_payload.get("algorithm") != entry["algorithm"]
        or artifact_payload.get("training_dataset_sha256")
        != entry["source_dataset_sha256"]
        or not isinstance(artifact_payload.get("training_observations"), list)
        or len(artifact_payload["training_observations"])
        != entry["training_observation_count"]
    ):
        raise ValueError(f"Model artifact contents are invalid for {entry['model_version']}")
    previous_month = ""
    for index, (observation, source_reference) in enumerate(
        zip(
            artifact_payload["training_observations"],
            entry["training_dataset_source_references"],
        )
    ):
        if (
            not isinstance(observation, dict)
            or observation.get("source_reference") != source_reference
            or not isinstance(observation.get("month"), str)
            or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", observation["month"])
        ):
            raise ValueError(
                f"Model artifact training metadata is invalid for "
                f"{entry['model_version']} at observation {index}"
            )
        if observation["month"] <= previous_month:
            raise ValueError(
                f"Model artifact training months are not chronological for "
                f"{entry['model_version']}"
            )
        previous_month = observation["month"]
        consumption = _registry_number(
            observation.get("net_consumption_kwh"),
            f"{entry['model_version']}.training_observations[{index}].net_consumption_kwh",
        )
        if consumption is None or consumption < 0:
            raise ValueError(
                f"Model artifact contains negative training consumption for "
                f"{entry['model_version']}"
            )
    if (
        artifact_payload["training_observations"][0]["month"]
        != entry["training_period_start"]
        or artifact_payload["training_observations"][-1]["month"]
        != entry["training_period_end"]
    ):
        raise ValueError(
            f"Model artifact training period does not match registry metadata for "
            f"{entry['model_version']}"
        )


def _verify_source_dataset_integrity(
    entry: dict[str, Any], source_dataset_path: str | Path
) -> None:
    source_path = Path(source_dataset_path)
    if not source_path.is_file():
        raise ValueError(f"Source dataset does not exist: {source_path}")
    if _sha256_file(source_path) != entry["source_dataset_sha256"]:
        raise ValueError(
            f"Source dataset SHA-256 mismatch for {entry['model_version']}"
        )


def _verify_model_integrity(
    entry: dict[str, Any],
    registry_path: str | Path,
    source_dataset_path: str | Path,
) -> None:
    _verify_artifact_integrity(entry, registry_path)
    _verify_source_dataset_integrity(entry, source_dataset_path)


def _artifact_payload(
    model_version: str,
    model_name: str,
    training_observations: list[ProductionObservation],
    source_dataset_sha256: str,
) -> dict[str, Any]:
    return {
        "artifact_schema_version": 1,
        "model_version": model_version,
        "model_name": model_name,
        "algorithm": ALGORITHMS[model_name],
        "training_dataset_sha256": source_dataset_sha256,
        "prediction_safeguard": "negative predictions are replaced with zero",
        "training_observations": [
            {
                "month": item.period_start.strftime("%Y-%m"),
                "net_consumption_kwh": _round_metric(item.net_consumption_kwh),
                "source_reference": item.source_reference,
            }
            for item in training_observations
        ],
    }


def _serialize_artifact(payload: dict[str, Any]) -> bytes:
    return (
        json.dumps(
            payload,
            indent=2,
            ensure_ascii=False,
            sort_keys=True,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")


def _write_new_artifact(path: Path, contents: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as output:
            output.write(contents)
            output.flush()
            os.fsync(output.fileno())
    except FileExistsError as exc:
        raise ValueError(f"Refusing to overwrite existing model artifact: {path}") from exc


def train_production_candidates(
    dataset_path: str | Path = DEFAULT_DATASET,
    approval_manifest_path: str | Path | None = DEFAULT_APPROVAL_MANIFEST,
    registry_path: str | Path = DEFAULT_REGISTRY,
    artifact_directory: str | Path = DEFAULT_ARTIFACT_DIRECTORY,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Evaluate and persist three candidates only after all production gates pass."""
    (
        report,
        observations,
        exclusions,
        evidence_counts,
        manifest_present,
        manifest_error,
    ) = (
        _read_validated_source(dataset_path, approval_manifest_path)
    )
    readiness = _readiness_payload(
        report,
        observations,
        exclusions,
        evidence_counts,
        manifest_present,
        manifest_error,
    )
    if not readiness["can_train_candidates"]:
        raise ProductionTrainingBlocked(readiness)

    dataset_file = Path(dataset_path)
    actual_source_hash = _sha256_file(dataset_file)
    if actual_source_hash != report.source_sha256:
        raise ValueError("Source dataset changed while production readiness was checked")
    registry_file = Path(registry_path)
    registry = load_model_registry(registry_file)
    registry_root = registry_file.resolve().parent
    artifact_root = Path(artifact_directory).resolve()
    if not artifact_root.is_relative_to(registry_root):
        raise ValueError("Artifact directory must be inside the registry directory")

    evaluation_rows = _chronological_evaluate(observations)
    if len(evaluation_rows) < MINIMUM_EVALUATION_PREDICTIONS:
        raise ProductionTrainingBlocked(readiness)
    metrics = {
        model_name: _calculate_metrics(evaluation_rows, model_name)
        for model_name in MODEL_NAMES
    }
    persistence_metrics = metrics[PERSISTENCE]
    created_at = _utc_timestamp(now)
    new_entries: list[dict[str, Any]] = []
    artifact_writes: list[tuple[Path, bytes]] = []
    for model_name in MODEL_NAMES:
        version = _next_version(registry, model_name)
        artifact = _artifact_payload(
            version, model_name, observations, report.source_sha256
        )
        contents = _serialize_artifact(artifact)
        artifact_path = artifact_root / f"{version}.json"
        if artifact_path.exists():
            raise ValueError(f"Refusing to overwrite existing model artifact: {artifact_path}")
        comparison = _comparison_to_persistence(
            model_name, metrics[model_name], persistence_metrics
        )
        if model_name == PERSISTENCE:
            decision = "awaiting_explicit_approval"
            decision_reason = (
                "Persistence is the reference candidate; explicit operator "
                "approval and promotion are still required."
            )
        elif comparison["improves_both_mae_and_rmse"]:
            decision = "awaiting_explicit_approval"
            decision_reason = (
                "The candidate improves both MAE and RMSE over persistence; "
                "explicit operator approval and promotion are still required."
            )
        else:
            decision = "not_eligible"
            decision_reason = (
                "The alternative does not strictly improve both MAE and RMSE "
                "over persistence."
            )
        new_entries.append(
            {
                "model_version": version,
                "model_name": model_name,
                "algorithm": ALGORITHMS[model_name],
                "status": "candidate",
                "created_at_utc": created_at,
                "training_dataset_source_references": [
                    item.source_reference for item in observations
                ],
                "source_dataset_sha256": report.source_sha256,
                "source_dataset_name": Path(report.source_path).name,
                "training_observation_count": len(observations),
                "training_period_start": observations[0].period_start.strftime(
                    "%Y-%m"
                ),
                "training_period_end": observations[-1].period_start.strftime(
                    "%Y-%m"
                ),
                "evaluation_observation_count": len(evaluation_rows),
                "metrics": metrics[model_name],
                "persistence_baseline_comparison": comparison,
                "evaluation_predictions": _evaluation_for_registry(
                    evaluation_rows, model_name
                ),
                "model_artifact_path": str(
                    artifact_path.resolve().relative_to(registry_root)
                ),
                "model_artifact_sha256": hashlib.sha256(contents).hexdigest(),
                "training_configuration": {
                    "code_version": LIFECYCLE_CODE_VERSION,
                    "policy_version": LIFECYCLE_CODE_VERSION,
                    "minimum_training_observations": MINIMUM_TRAINING_OBSERVATIONS,
                    "minimum_evaluation_predictions": MINIMUM_EVALUATION_PREDICTIONS,
                    "initial_training_observations_for_backtest": (
                        MINIMUM_TRAINING_OBSERVATIONS
                    ),
                    "evaluation_method": (
                        "expanding_window_chronological_walk_forward"
                    ),
                    "random_split": False,
                    "calendar_month_imputation": False,
                    "candidate_final_fit_observations": len(observations),
                    "prediction_safeguard": (
                        "replace any negative prediction with zero and record "
                        "whether applied"
                    ),
                },
                "promotion_decision": {
                    "decision": decision,
                    "reason": decision_reason,
                    "decided_at_utc": created_at,
                },
                "approval_identifier": None,
                "approval_timestamp_utc": None,
            }
        )
        artifact_writes.append((artifact_path, contents))

    versions = {entry["model_version"] for entry in registry["models"]}
    if any(entry["model_version"] in versions for entry in new_entries):
        raise ValueError("Refusing to overwrite an existing model version")
    new_registry = json.loads(json.dumps(registry))
    new_registry["models"].extend(new_entries)
    new_registry["models"].sort(key=lambda entry: entry["model_version"])
    new_registry["lifecycle_events"].extend(
        {
            "event": "candidate_created",
            "model_version": entry["model_version"],
            "timestamp_utc": created_at,
            "reason": entry["promotion_decision"]["reason"],
        }
        for entry in new_entries
    )

    written: list[Path] = []
    try:
        for path, contents in artifact_writes:
            _write_new_artifact(path, contents)
            written.append(path)
        _save_registry(registry_file, new_registry)
    except (OSError, ValueError):
        for path in written:
            path.unlink(missing_ok=True)
        raise
    return {
        "readiness": readiness,
        "candidate_versions": [entry["model_version"] for entry in new_entries],
        "registry": new_registry,
    }


def _assert_candidate_evaluation(entry: dict[str, Any]) -> None:
    if entry["training_observation_count"] < MINIMUM_TRAINING_OBSERVATIONS:
        raise ValueError("Candidate does not meet the minimum training observations")
    if entry["evaluation_observation_count"] < MINIMUM_EVALUATION_PREDICTIONS:
        raise ValueError("Candidate does not meet the minimum holdout predictions")
    if not entry["evaluation_predictions"]:
        raise ValueError("Candidate has no chronological evaluation predictions")
    if not _candidate_is_promotable(entry):
        raise ValueError(
            "Alternative candidate must strictly improve both MAE and RMSE over persistence"
        )


def _holdout_signature(entry: dict[str, Any]) -> tuple[tuple[str, str, float], ...]:
    return tuple(
        (
            prediction["month"],
            prediction["source_reference"],
            prediction["actual_kwh"],
        )
        for prediction in entry["evaluation_predictions"]
    )


def _compare_with_active_model(
    registry: dict[str, Any],
    candidate: dict[str, Any],
    active: dict[str, Any],
) -> dict[str, Any]:
    candidate_code_version = candidate["training_configuration"].get("code_version")
    signature = _holdout_signature(candidate)
    active_algorithm_runs = [
        entry
        for entry in registry["models"]
        if entry["model_name"] == active["model_name"]
        and entry["source_dataset_sha256"] == candidate["source_dataset_sha256"]
        and entry["training_dataset_source_references"]
        == candidate["training_dataset_source_references"]
        and entry["training_configuration"].get("code_version")
        == candidate_code_version
        and _holdout_signature(entry) == signature
    ]
    if not active_algorithm_runs:
        raise ValueError(
            "Cannot compare candidate with the active model on the same "
            "chronological holdout observations"
        )
    active_metrics = active_algorithm_runs[0]["metrics"]
    candidate_metrics = candidate["metrics"]
    mae_improvement = active_metrics["mae_kwh"] - candidate_metrics["mae_kwh"]
    rmse_improvement = active_metrics["rmse_kwh"] - candidate_metrics["rmse_kwh"]
    improves_both = mae_improvement > 0 and rmse_improvement > 0
    return {
        "active_model_version": active["model_version"],
        "active_model_name": active["model_name"],
        "active_algorithm_evaluation_model_version": active_algorithm_runs[0][
            "model_version"
        ],
        "source_dataset_sha256": candidate["source_dataset_sha256"],
        "holdout_months": [item[0] for item in signature],
        "active_model_metrics": active_metrics,
        "candidate_model_version": candidate["model_version"],
        "candidate_model_name": candidate["model_name"],
        "candidate_metrics": candidate_metrics,
        "mae_improvement_over_active_kwh": mae_improvement,
        "rmse_improvement_over_active_kwh": rmse_improvement,
        "strictly_improves_both": improves_both,
    }


def approve_candidate(
    model_version: str,
    approval_identifier: str,
    reason: str,
    source_dataset_path: str | Path,
    registry_path: str | Path = DEFAULT_REGISTRY,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Approve a tested candidate without making it active."""
    approval_id = _validate_operator_id(
        approval_identifier, "approval_identifier"
    )
    decision_reason = _nonempty_string(reason, "approval reason")
    registry_file = Path(registry_path)
    registry = load_model_registry(registry_file)
    entry = _find_model(registry, model_version)
    if entry["status"] != "candidate":
        raise ValueError(
            f"Only candidate models can be approved; {model_version} is "
            f"{entry['status']}"
        )
    _assert_candidate_evaluation(entry)
    _verify_model_integrity(entry, registry_file, source_dataset_path)

    timestamp = _utc_timestamp(now)
    entry["status"] = "approved"
    entry["approval_identifier"] = approval_id
    entry["approval_timestamp_utc"] = timestamp
    entry["promotion_decision"] = {
        "decision": "approved_pending_promotion",
        "reason": decision_reason,
        "decided_at_utc": timestamp,
    }
    registry["lifecycle_events"].append(
        {
            "event": "candidate_approved",
            "model_version": model_version,
            "approval_identifier": approval_id,
            "timestamp_utc": timestamp,
            "reason": decision_reason,
        }
    )
    _save_registry(registry_file, registry)
    return entry


def promote_approved_model(
    model_version: str,
    reason: str,
    source_dataset_path: str | Path,
    registry_path: str | Path = DEFAULT_REGISTRY,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Promote an explicitly approved candidate while retaining the former active."""
    decision_reason = _nonempty_string(reason, "promotion reason")
    registry_file = Path(registry_path)
    registry = load_model_registry(registry_file)
    entry = _find_model(registry, model_version)
    if entry["status"] != "approved":
        raise ValueError(
            f"Only approved models can be promoted; {model_version} is "
            f"{entry['status']}"
        )
    if not entry["approval_identifier"] or not entry["approval_timestamp_utc"]:
        raise ValueError("Model has no recorded explicit approval")
    _assert_candidate_evaluation(entry)
    _verify_model_integrity(entry, registry_file, source_dataset_path)

    timestamp = _utc_timestamp(now)
    previous_version = registry["active_model_version"]
    active_comparison: dict[str, Any] | None = None
    if previous_version is not None:
        previous = _find_model(registry, previous_version)
        active_comparison = _compare_with_active_model(registry, entry, previous)
        if not active_comparison["strictly_improves_both"]:
            reason = (
                "Candidate must have strictly lower MAE and RMSE than the active "
                "model on the same chronological holdout observations."
            )
            registry["lifecycle_events"].append(
                {
                    "event": "promotion_blocked",
                    "model_version": model_version,
                    "previous_active_model_version": previous_version,
                    "timestamp_utc": timestamp,
                    "reason": reason,
                    "active_model_comparison": active_comparison,
                }
            )
            _save_registry(registry_file, registry)
            raise ValueError(reason)
        previous["status"] = "approved"
    entry["status"] = "active"
    entry["promotion_decision"] = {
        "decision": "promoted",
        "reason": decision_reason,
        "decided_at_utc": timestamp,
        "active_model_comparison": active_comparison,
    }
    registry["active_model_version"] = model_version
    registry["lifecycle_events"].append(
        {
            "event": "model_promoted",
            "model_version": model_version,
            "previous_active_model_version": previous_version,
            "timestamp_utc": timestamp,
            "reason": decision_reason,
            "active_model_comparison": active_comparison,
        }
    )
    _save_registry(registry_file, registry)
    return entry


def rollback_active_model(
    model_version: str,
    operator_identifier: str,
    reason: str,
    source_dataset_path: str | Path,
    registry_path: str | Path = DEFAULT_REGISTRY,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Restore a previous approved version and retain both versions for audit."""
    # Retained for API compatibility; historical rollback does not depend on it.
    _ = source_dataset_path
    operator_id = _validate_operator_id(operator_identifier, "operator_identifier")
    decision_reason = _nonempty_string(reason, "rollback reason")
    registry_file = Path(registry_path)
    registry = load_model_registry(registry_file)
    current_version = registry["active_model_version"]
    if current_version is None:
        raise ValueError("Cannot roll back because there is no active model")
    if model_version == current_version:
        raise ValueError("Rollback target is already the active model")
    target = _find_model(registry, model_version)
    if target["status"] != "approved":
        raise ValueError(
            f"Rollback target must be an approved model; {model_version} is "
            f"{target['status']}"
        )
    _assert_candidate_evaluation(target)
    _verify_artifact_integrity(target, registry_file)

    timestamp = _utc_timestamp(now)
    current = _find_model(registry, current_version)
    current["status"] = "approved"
    target["status"] = "active"
    target["promotion_decision"] = {
        "decision": "rollback_activated",
        "reason": decision_reason,
        "decided_at_utc": timestamp,
    }
    registry["active_model_version"] = model_version
    registry["lifecycle_events"].append(
        {
            "event": "model_rollback",
            "model_version": model_version,
            "previous_active_model_version": current_version,
            "operator_identifier": operator_id,
            "timestamp_utc": timestamp,
            "reason": decision_reason,
            "source_dataset_sha256": target["source_dataset_sha256"],
            "training_dataset_source_references": target[
                "training_dataset_source_references"
            ],
        }
    )
    _save_registry(registry_file, registry)
    return target


def reject_candidate(
    model_version: str,
    operator_identifier: str,
    reason: str,
    registry_path: str | Path = DEFAULT_REGISTRY,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Record an explicit rejection of a candidate."""
    operator_id = _validate_operator_id(operator_identifier, "operator_identifier")
    decision_reason = _nonempty_string(reason, "rejection reason")
    registry = load_model_registry(registry_path)
    entry = _find_model(registry, model_version)
    if entry["status"] != "candidate":
        raise ValueError(
            f"Only candidate models can be rejected; {model_version} is "
            f"{entry['status']}"
        )
    timestamp = _utc_timestamp(now)
    entry["status"] = "rejected"
    entry["promotion_decision"] = {
        "decision": "rejected",
        "reason": decision_reason,
        "decided_at_utc": timestamp,
    }
    registry["lifecycle_events"].append(
        {
            "event": "candidate_rejected",
            "model_version": model_version,
            "operator_identifier": operator_id,
            "timestamp_utc": timestamp,
            "reason": decision_reason,
        }
    )
    _save_registry(Path(registry_path), registry)
    return entry


def review_candidate(
    model_version: str, registry_path: str | Path = DEFAULT_REGISTRY
) -> dict[str, Any]:
    """Return a validated candidate entry for operator review."""
    registry = load_model_registry(registry_path)
    entry = _find_model(registry, model_version)
    if entry["status"] not in {"candidate", "approved", "active", "rejected", "archived"}:
        raise ValueError(f"Unknown lifecycle state for {model_version}")
    return entry


def list_registered_models(
    registry_path: str | Path = DEFAULT_REGISTRY,
) -> dict[str, Any]:
    """Return validated registry metadata without touching model artifacts."""
    return load_model_registry(registry_path)
