"""Retrospective performance tracking for the monthly net-consumption experiment."""

from __future__ import annotations

import csv
import json
import math
import re
from datetime import date
from decimal import Decimal, DecimalException, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from app.ml.experimental_monthly_forecast import MODEL_NAMES
from app.services.dataset_validation import TOLERANCE

EXPERIMENT_NAME = "experimental_monthly_net_grid_consumption_forecast"
EXPERIMENT_TARGET = "Net Consumption (kWh)"
OUTPUT_QUANTUM = Decimal("0.01")
MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
EVALUATION_FIELDS = (
    "actual_month",
    "months_since_previous_eligible_observation",
    "source_reference",
    "actual_net_consumption_kwh",
    *(f"{name}_predicted_kwh" for name in MODEL_NAMES),
)
ACTUAL_EVIDENCE_STATUSES = {"verified_actual", "unverified_actual"}
REPORT_NAME = "experimental_monthly_net_consumption_performance_tracking"
REPORT_VERSION = 1


def _required(mapping: dict[str, Any], key: str, parent: str) -> Any:
    if key not in mapping:
        raise ValueError(f"Missing required field: {parent}.{key}")
    return mapping[key]


def _month(value: Any, field: str) -> date:
    if not isinstance(value, str) or not MONTH_PATTERN.fullmatch(value):
        raise ValueError(f"{field} must use valid YYYY-MM format")
    try:
        return date.fromisoformat(f"{value}-01")
    except ValueError as exc:
        raise ValueError(f"{field} must use valid YYYY-MM format") from exc


def _month_index(value: date) -> int:
    return value.year * 12 + value.month - 1


def _decimal(value: Any, field: str, *, csv_value: bool = False) -> Decimal:
    if csv_value:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be a finite numeric value")
        raw_value: Any = value.strip()
    else:
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"{field} must be a finite numeric value")
        raw_value = value
    try:
        result = Decimal(str(raw_value))
    except (DecimalException, ValueError) as exc:
        raise ValueError(f"{field} must be a finite numeric value") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be a finite numeric value")
    return result


def _nonnegative_decimal(value: Any, field: str, *, csv_value: bool = False) -> Decimal:
    result = _decimal(value, field, csv_value=csv_value)
    if result < 0:
        raise ValueError(f"{field} must be nonnegative")
    return result


def _rounded(value: Decimal | None) -> float | None:
    if value is None:
        return None
    try:
        rounded = value.quantize(OUTPUT_QUANTUM, rounding=ROUND_HALF_UP)
    except DecimalException as exc:
        raise ValueError("A calculated metric is outside the supported numeric range") from exc
    if not rounded.is_finite():
        raise ValueError("A calculated metric is not finite")
    result = float(rounded)
    if not math.isfinite(result):
        raise ValueError("A calculated metric is outside the supported numeric range")
    return result


def _validate_experiment(report: Any) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    if not isinstance(report, dict):
        raise ValueError("Experiment report must contain a JSON object")
    experiment = _required(report, "experiment", "report")
    if not isinstance(experiment, dict):
        raise ValueError("experiment must be a JSON object")

    name = _required(experiment, "name", "experiment")
    if name != EXPERIMENT_NAME:
        raise ValueError(f"experiment.name must be {EXPERIMENT_NAME!r}")
    version = _required(experiment, "version", "experiment")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError("experiment.version must be a positive integer")
    target = _required(experiment, "target", "experiment")
    if target != EXPERIMENT_TARGET:
        raise ValueError(f"experiment.target must be {EXPERIMENT_TARGET!r}")

    source = _required(experiment, "source", "experiment")
    if not isinstance(source, dict):
        raise ValueError("experiment.source must be a JSON object")
    source_sha256 = _required(source, "sha256", "experiment.source")
    if (
        not isinstance(source_sha256, str)
        or re.fullmatch(r"[0-9a-fA-F]{64}", source_sha256) is None
    ):
        raise ValueError("experiment.source.sha256 must be a 64-character SHA-256")

    observation_count = _required(
        experiment, "eligible_observation_count", "experiment"
    )
    if (
        isinstance(observation_count, bool)
        or not isinstance(observation_count, int)
        or observation_count < 1
    ):
        raise ValueError(
            "experiment.eligible_observation_count must be a positive integer"
        )
    evaluation_count = _required(
        experiment,
        "chronological_evaluation_prediction_count",
        "experiment",
    )
    if (
        isinstance(evaluation_count, bool)
        or not isinstance(evaluation_count, int)
        or evaluation_count < 0
    ):
        raise ValueError(
            "experiment.chronological_evaluation_prediction_count "
            "must be a non-negative integer"
        )

    raw_observations = _required(report, "eligible_observations", "report")
    if not isinstance(raw_observations, list):
        raise ValueError("eligible_observations must be a list")
    if len(raw_observations) != observation_count:
        raise ValueError(
            "experiment.eligible_observation_count does not match "
            "eligible_observations"
        )
    observations: dict[str, dict[str, Any]] = {}
    previous_month: date | None = None
    for index, raw_observation in enumerate(raw_observations):
        field = f"eligible_observations[{index}]"
        if not isinstance(raw_observation, dict):
            raise ValueError(f"{field} must be a JSON object")
        month_text = _required(raw_observation, "month", field)
        parsed_month = _month(month_text, f"{field}.month")
        if month_text in observations:
            raise ValueError(f"Duplicate eligible observation month: {month_text}")
        if previous_month is not None and parsed_month <= previous_month:
            raise ValueError("eligible_observations must be chronologically ordered")
        previous_month = parsed_month

        evidence = _required(raw_observation, "evidence_status", field)
        if (
            not isinstance(evidence, str)
            or evidence not in ACTUAL_EVIDENCE_STATUSES
        ):
            raise ValueError(
                f"{field}.evidence_status must be verified_actual or "
                "unverified_actual; ineligible records cannot be compared"
            )
        actual = _nonnegative_decimal(
            _required(raw_observation, "net_consumption_kwh", field),
            f"{field}.net_consumption_kwh",
        )
        source_reference = _required(raw_observation, "source_reference", field)
        if not isinstance(source_reference, str) or not source_reference.strip():
            raise ValueError(f"{field}.source_reference must be a non-empty string")
        observations[month_text] = {
            "month": parsed_month,
            "actual": actual,
            "source_reference": source_reference,
            "evidence_status": evidence,
        }

    raw_models = _required(report, "model_comparison", "report")
    if not isinstance(raw_models, dict):
        raise ValueError("model_comparison must be a JSON object")
    if set(raw_models) != set(MODEL_NAMES):
        raise ValueError(
            "model_comparison must contain exactly the three expected models: "
            + ", ".join(MODEL_NAMES)
        )
    for model_name, model_metrics in raw_models.items():
        if not isinstance(model_metrics, dict):
            raise ValueError(f"model_comparison.{model_name} must be a JSON object")

    return {
        "name": name,
        "version": version,
        "target": target,
        "source_sha256": source_sha256,
        "evaluation_count": evaluation_count,
        "observations": observations,
    }, raw_models


def _validate_evaluation_rows(
    rows: list[dict[str, Any]], experiment_data: dict[str, Any]
) -> list[dict[str, Any]]:
    expected_count = experiment_data["evaluation_count"]
    if len(rows) != expected_count:
        raise ValueError(
            "Evaluation CSV row count does not match "
            "experiment.chronological_evaluation_prediction_count"
        )

    observations = experiment_data["observations"]
    eligible_months = list(observations)
    validated_rows: list[dict[str, Any]] = []
    seen_months: set[str] = set()
    previous_month: date | None = None
    for index, row in enumerate(rows):
        row_number = index + 2
        for field in EVALUATION_FIELDS:
            if field not in row:
                raise ValueError(f"Evaluation CSV is missing required field: {field}")
        month_text = row["actual_month"]
        parsed_month = _month(month_text, f"evaluation row {row_number}.actual_month")
        if month_text in seen_months:
            raise ValueError(f"Duplicate evaluation month: {month_text}")
        if previous_month is not None and parsed_month <= previous_month:
            raise ValueError("Evaluation rows must be chronologically ordered")
        previous_month = parsed_month
        seen_months.add(month_text)

        if month_text not in observations:
            raise ValueError(
                f"Evaluation month {month_text} is not an eligible observation"
            )
        observation = observations[month_text]
        observation_index = eligible_months.index(month_text)
        if observation_index == 0:
            raise ValueError(
                f"Evaluation month {month_text} has no previous eligible observation"
            )
        expected_gap = _month_index(observation["month"]) - _month_index(
            observations[eligible_months[observation_index - 1]]["month"]
        )
        gap_text = row["months_since_previous_eligible_observation"]
        try:
            gap = int(gap_text)
        except (TypeError, ValueError) as exc:
            raise ValueError(
                f"Evaluation row {row_number} has invalid gap metadata"
            ) from exc
        if str(gap) != str(gap_text).strip() or gap < 1 or gap != expected_gap:
            raise ValueError(
                f"Evaluation row {row_number} has invalid gap metadata: "
                f"expected {expected_gap}"
            )

        source_reference = row["source_reference"]
        if (
            not isinstance(source_reference, str)
            or source_reference != observation["source_reference"]
        ):
            raise ValueError(
                f"Evaluation source reference does not match observation for "
                f"{month_text}"
            )
        actual = _nonnegative_decimal(
            row["actual_net_consumption_kwh"],
            f"evaluation row {row_number}.actual_net_consumption_kwh",
            csv_value=True,
        )
        if abs(actual - observation["actual"]) > TOLERANCE:
            raise ValueError(
                f"Evaluation actual consumption does not match the eligible "
                f"observation within {TOLERANCE} kWh for {month_text}"
            )
        predictions = {
            model_name: _nonnegative_decimal(
                row[f"{model_name}_predicted_kwh"],
                f"evaluation row {row_number}.{model_name}_predicted_kwh",
                csv_value=True,
            )
            for model_name in MODEL_NAMES
        }
        validated_rows.append(
            {
                "month": month_text,
                "actual": actual,
                "predictions": predictions,
                "evidence_status": observation["evidence_status"],
                "source_reference": source_reference,
            }
        )
    return validated_rows


def _comparisons(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    comparisons: list[dict[str, Any]] = []
    for row in rows:
        for model_name in MODEL_NAMES:
            actual = row["actual"]
            predicted = row["predictions"][model_name]
            signed_error = predicted - actual
            absolute_error = abs(signed_error)
            percentage_error = (
                absolute_error / actual * Decimal(100)
                if actual != 0
                else None
            )
            comparisons.append(
                {
                    "month": row["month"],
                    "model_name": model_name,
                    "actual_net_consumption_kwh": _rounded(actual),
                    "predicted_net_consumption_kwh": _rounded(predicted),
                    "signed_error_kwh": _rounded(signed_error),
                    "absolute_error_kwh": _rounded(absolute_error),
                    "absolute_percentage_error_percent": _rounded(
                        percentage_error
                    ),
                    "evidence_status": row["evidence_status"],
                    "source_reference": row["source_reference"],
                }
            )
    return comparisons


def _model_metrics(
    rows: list[dict[str, Any]], model_name: str
) -> dict[str, Any]:
    errors = [
        row["predictions"][model_name] - row["actual"]
        for row in rows
    ]
    absolute_errors = [abs(error) for error in errors]
    count = len(errors)
    mape_values = [
        absolute_error / row["actual"] * Decimal(100)
        for row, absolute_error in zip(rows, absolute_errors)
        if row["actual"] != 0
    ]
    if not count:
        return {
            "evaluated_prediction_count": 0,
            "mae_kwh": None,
            "rmse_kwh": None,
            "mape_percent": None,
            "mape_included_count": 0,
            "zero_actuals_excluded_from_mape": 0,
            "mean_signed_error_kwh": None,
            "overprediction_count": 0,
            "underprediction_count": 0,
            "exact_prediction_count": 0,
        }
    try:
        mae = sum(absolute_errors, Decimal(0)) / Decimal(count)
        rmse = (
            sum((error**2 for error in errors), Decimal(0)) / Decimal(count)
        ).sqrt()
        mape = (
            sum(mape_values, Decimal(0)) / Decimal(len(mape_values))
            if mape_values
            else None
        )
        mean_signed_error = sum(errors, Decimal(0)) / Decimal(count)
    except DecimalException as exc:
        raise ValueError("Unable to calculate finite performance metrics") from exc
    return {
        "evaluated_prediction_count": count,
        "mae_kwh": _rounded(mae),
        "rmse_kwh": _rounded(rmse),
        "mape_percent": _rounded(mape),
        "mape_included_count": len(mape_values),
        "zero_actuals_excluded_from_mape": count - len(mape_values),
        "mean_signed_error_kwh": _rounded(mean_signed_error),
        "overprediction_count": sum(error > 0 for error in errors),
        "underprediction_count": sum(error < 0 for error in errors),
        "exact_prediction_count": sum(error == 0 for error in errors),
    }


def _metrics_by_model(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {name: _model_metrics(rows, name) for name in MODEL_NAMES}


def build_performance_report(
    experiment_report: Any, evaluation_rows: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Validate the source artifacts and build deterministic performance results."""
    experiment_data, _ = _validate_experiment(experiment_report)
    validated_rows = _validate_evaluation_rows(evaluation_rows, experiment_data)
    comparisons = _comparisons(validated_rows)
    exploratory_rows = [
        row for row in validated_rows
        if row["evidence_status"] == "unverified_actual"
    ]
    verified_rows = [
        row for row in validated_rows
        if row["evidence_status"] == "verified_actual"
    ]
    evidence_statuses = {row["evidence_status"] for row in validated_rows}
    if not evidence_statuses:
        overall_evidence_status = "no_comparisons"
    elif evidence_statuses == {"verified_actual"}:
        overall_evidence_status = "verified_actual"
    elif evidence_statuses == {"unverified_actual"}:
        overall_evidence_status = "unverified_actual"
    else:
        overall_evidence_status = "mixed_verified_and_unverified_actual"

    exploratory_months = [row["month"] for row in exploratory_rows]
    verified_months = [row["month"] for row in verified_rows]
    if verified_rows:
        official_status = "verified_performance_available"
        official_metrics: dict[str, Any] | None = _metrics_by_model(verified_rows)
    else:
        official_status = "insufficient_verified_data"
        official_metrics = None

    report = {
        "report": {"name": REPORT_NAME, "version": REPORT_VERSION},
        "source_experiment": {
            "name": experiment_data["name"],
            "version": experiment_data["version"],
            "target": experiment_data["target"],
            "source_workbook_sha256": experiment_data["source_sha256"],
        },
        "tracking_type": "retrospective_chronological_backtest",
        "overall_evidence_status": overall_evidence_status,
        "comparison_month_count": len(validated_rows),
        "comparison_months": [row["month"] for row in validated_rows],
        "signed_error_interpretation": {
            "positive": "overprediction",
            "negative": "underprediction",
            "zero": "exact prediction",
            "not_an_accuracy_score": True,
        },
        "month_level_comparisons": comparisons,
        "exploratory_performance": {
            "status": (
                "exploratory_unverified"
                if exploratory_rows
                else "no_unverified_comparisons"
            ),
            "evidence_status": "unverified_actual",
            "comparison_month_count": len(exploratory_rows),
            "comparison_months": exploratory_months,
            "models": _metrics_by_model(exploratory_rows),
        },
        "official_verified_performance": {
            "status": official_status,
            "verified_comparison_count": len(verified_rows),
            "comparison_months": verified_months,
            "metrics": official_metrics,
        },
        "limitations": [
            "This is a retrospective chronological backtest of stored point predictions, not live production monitoring.",
            "The current evaluation contains only eight predictions, which is too small to establish robust generalization or seasonal stability.",
            "Current bill-backed actual observations are unverified; exploratory metrics are not official verified performance claims.",
            "Official metrics use verified_actual evidence only and are unavailable when no verified comparison exists.",
            "MAPE excludes zero-actual months; its included count and excluded-zero count are reported.",
            "The results do not imply model approval, operational suitability, a confidence level, or an accuracy percentage.",
        ],
        "production_monitoring": {
            "live_monitoring": False,
            "statement": (
                "This retrospective report does not implement or claim live "
                "production monitoring."
            ),
        },
    }
    return report, comparisons


def load_experiment_report(path: str | Path) -> dict[str, Any]:
    """Read the experiment JSON without modifying it."""
    source_path = Path(path)
    try:
        value = json.loads(source_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"Unable to read experiment report {source_path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Experiment report {source_path} is not valid JSON: {exc.msg}"
        ) from exc
    if not isinstance(value, dict):
        raise ValueError(f"Experiment report {source_path} must contain a JSON object")
    return value


def load_evaluation_csv(path: str | Path) -> list[dict[str, Any]]:
    """Read evaluation rows, rejecting malformed or duplicate CSV headings."""
    source_path = Path(path)
    try:
        with source_path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if reader.fieldnames is None:
                raise ValueError("Evaluation CSV has no header row")
            if len(reader.fieldnames) != len(set(reader.fieldnames)):
                raise ValueError("Evaluation CSV contains duplicate column headings")
            missing = [field for field in EVALUATION_FIELDS if field not in reader.fieldnames]
            if missing:
                raise ValueError(
                    "Evaluation CSV is missing required fields: "
                    + ", ".join(missing)
                )
            rows = []
            for row_number, row in enumerate(reader, start=2):
                if None in row:
                    raise ValueError(
                        f"Evaluation CSV row {row_number} has more values than headers"
                    )
                rows.append(row)
            return rows
    except ValueError:
        raise
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ValueError(f"Unable to read evaluation CSV {source_path}: {exc}") from exc


def track_prediction_performance(
    experiment_json_path: str | Path, evaluation_csv_path: str | Path
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Load, validate, and track the existing experiment's stored predictions."""
    report = load_experiment_report(experiment_json_path)
    rows = load_evaluation_csv(evaluation_csv_path)
    return build_performance_report(report, rows)


def write_tracking_csv(path: str | Path, comparisons: list[dict[str, Any]]) -> None:
    """Write all model/month comparisons in deterministic chronological order."""
    fieldnames = [
        "month",
        "model_name",
        "actual_net_consumption_kwh",
        "predicted_net_consumption_kwh",
        "signed_error_kwh",
        "absolute_error_kwh",
        "absolute_percentage_error_percent",
        "evidence_status",
        "source_reference",
    ]
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(comparisons)
