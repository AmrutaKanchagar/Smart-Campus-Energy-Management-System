"""Transparent evidence assessment for experimental monthly forecasts."""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Any

EVIDENCE_STATUSES = (
    "verified_actual",
    "unverified_actual",
    "estimated",
    "missing",
    "rejected",
)
MINIMUM_EVALUATION_PREDICTIONS = 10
MONTH_PATTERN = re.compile(r"^\d{4}-\d{2}$")
_FORBIDDEN_TRAINING_STATUSES = {"estimated", "missing", "rejected"}


def _mapping(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be a JSON object")
    return value


def _required(mapping: dict[str, Any], key: str, parent: str) -> Any:
    if key not in mapping:
        raise ValueError(f"Missing required field: {parent}.{key}")
    return mapping[key]


def _required_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field} must be a non-negative integer")
    return value


def _parse_month(value: Any, field: str) -> date:
    if not isinstance(value, str) or not MONTH_PATTERN.fullmatch(value):
        raise ValueError(f"{field} must use YYYY-MM format")
    try:
        year, month = (int(part) for part in value.split("-"))
        return date(year, month, 1)
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid calendar month") from exc


def _month_index(value: date) -> int:
    return value.year * 12 + value.month - 1


def _metric_value(value: Any, field: str, *, optional: bool) -> int | float | None:
    if value is None and optional:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError(f"{field} must be a finite non-negative number")
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite or value < 0:
        raise ValueError(f"{field} must be a finite non-negative number")
    return value


def _validate_report(report: Any) -> dict[str, Any]:
    root = _mapping(report, "experiment report")
    experiment = _mapping(
        _required(root, "experiment", "report"), "experiment"
    )
    name = _required(experiment, "name", "experiment")
    version = _required(experiment, "version", "experiment")
    source = _mapping(_required(experiment, "source", "experiment"), "experiment.source")
    source_sha256 = _required(source, "sha256", "experiment.source")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("experiment.name must be a non-empty string")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError("experiment.version must be a positive integer")
    if (
        not isinstance(source_sha256, str)
        or re.fullmatch(r"[0-9a-fA-F]{64}", source_sha256) is None
    ):
        raise ValueError("experiment.source.sha256 must be a 64-character SHA-256")

    evaluation_count = _required_int(
        _required(
            experiment,
            "chronological_evaluation_prediction_count",
            "experiment",
        ),
        "experiment.chronological_evaluation_prediction_count",
    )
    eligible_count = _required_int(
        _required(experiment, "eligible_observation_count", "experiment"),
        "experiment.eligible_observation_count",
    )
    missing_months = _required(
        experiment,
        "calendar_months_without_an_eligible_observation",
        "experiment",
    )
    if not isinstance(missing_months, list):
        raise ValueError(
            "experiment.calendar_months_without_an_eligible_observation "
            "must be a list"
        )
    seen_missing_months: set[str] = set()
    for index, month in enumerate(missing_months):
        _parse_month(
            month,
            "experiment.calendar_months_without_an_eligible_observation"
            f"[{index}]",
        )
        if month in seen_missing_months:
            raise ValueError(
                "experiment.calendar_months_without_an_eligible_observation "
                f"contains duplicate month {month}"
            )
        seen_missing_months.add(month)

    observations = _required(root, "eligible_observations", "report")
    if not isinstance(observations, list):
        raise ValueError("eligible_observations must be a list")
    if not observations:
        raise ValueError("eligible_observations must contain at least one record")
    if len(observations) != eligible_count:
        raise ValueError(
            "experiment.eligible_observation_count does not match "
            "eligible_observations"
        )
    status_counts = dict.fromkeys(EVIDENCE_STATUSES, 0)
    eligible_months: list[date] = []
    seen_months: set[str] = set()
    for index, item in enumerate(observations):
        observation = _mapping(item, f"eligible_observations[{index}]")
        month_value = _required(observation, "month", f"eligible_observations[{index}]")
        month = _parse_month(month_value, f"eligible_observations[{index}].month")
        if month_value in seen_months:
            raise ValueError(f"Duplicate eligible observation month: {month_value}")
        seen_months.add(month_value)
        eligible_months.append(month)
        evidence_status = _required(
            observation, "evidence_status", f"eligible_observations[{index}]"
        )
        if (
            not isinstance(evidence_status, str)
            or evidence_status not in status_counts
        ):
            raise ValueError(
                f"eligible_observations[{index}].evidence_status is not recognized"
            )
        if evidence_status in _FORBIDDEN_TRAINING_STATUSES:
            raise ValueError(
                f"{evidence_status} observations must not appear in "
                "eligible_observations"
            )
        status_counts[evidence_status] += 1

    ordered_eligible_months = sorted(eligible_months)
    derived_missing_months: list[str] = []
    for previous_month, next_month in zip(
        ordered_eligible_months, ordered_eligible_months[1:]
    ):
        for month_index in range(
            _month_index(previous_month) + 1,
            _month_index(next_month),
        ):
            year, month_offset = divmod(month_index, 12)
            derived_missing_months.append(
                f"{year:04d}-{month_offset + 1:02d}"
            )
    if missing_months != derived_missing_months:
        raise ValueError(
            "experiment.calendar_months_without_an_eligible_observation "
            "does not match gaps derived from eligible_observations"
        )

    comparison = _mapping(
        _required(root, "model_comparison", "report"), "model_comparison"
    )
    if not comparison:
        raise ValueError("model_comparison must contain at least one model")
    model_metrics: dict[str, dict[str, int | float | None]] = {}
    metric_fields = ("mae_kwh", "rmse_kwh", "mape_percent")
    for model_name, raw_metrics in comparison.items():
        if not isinstance(model_name, str) or not model_name.strip():
            raise ValueError("model_comparison keys must be non-empty strings")
        metrics = _mapping(raw_metrics, f"model_comparison.{model_name}")
        model_count = _required_int(
            _required(metrics, "n_predictions", f"model_comparison.{model_name}"),
            f"model_comparison.{model_name}.n_predictions",
        )
        if model_count != evaluation_count:
            raise ValueError(
                f"model_comparison.{model_name}.n_predictions does not match "
                "experiment.chronological_evaluation_prediction_count"
            )
        model_metrics[model_name] = {"n_predictions": model_count}
        for field in metric_fields:
            metric = _metric_value(
                _required(metrics, field, f"model_comparison.{model_name}"),
                f"model_comparison.{model_name}.{field}",
                optional=field == "mape_percent",
            )
            if metric is None and field != "mape_percent":
                raise ValueError(
                    f"model_comparison.{model_name}.{field} cannot be null"
                )
            model_metrics[model_name][field] = metric

    selection = _mapping(_required(root, "selection", "report"), "selection")
    selected_model = _required(selection, "model_name", "selection")
    if not isinstance(selected_model, str) or selected_model not in model_metrics:
        raise ValueError("selection.model_name must name a model in model_comparison")

    forecast = _mapping(_required(root, "future_forecast", "report"), "future_forecast")
    forecast_month_value = _required(forecast, "forecast_month", "future_forecast")
    forecast_month = _parse_month(
        forecast_month_value, "future_forecast.forecast_month"
    )
    latest_observation_month = max(eligible_months)
    latest_observation_label = latest_observation_month.strftime("%Y-%m")
    last_training_month = _parse_month(
        _required(forecast, "last_training_month", "future_forecast"),
        "future_forecast.last_training_month",
    )
    if last_training_month != latest_observation_month:
        raise ValueError(
            "future_forecast.last_training_month does not match the latest "
            "eligible observation"
        )
    months_since_observation = _month_index(forecast_month) - _month_index(
        latest_observation_month
    )
    if months_since_observation < 0:
        raise ValueError(
            "future_forecast.forecast_month precedes the latest eligible observation"
        )
    reported_month_gap = _required_int(
        _required(
            forecast,
            "months_since_last_eligible_observation",
            "future_forecast",
        ),
        "future_forecast.months_since_last_eligible_observation",
    )
    if reported_month_gap != months_since_observation:
        raise ValueError(
            "future_forecast.months_since_last_eligible_observation does not "
            "match forecast_month and the latest eligible observation"
        )

    return {
        "experiment_name": name,
        "experiment_version": version,
        "source_sha256": source_sha256,
        "evaluation_count": evaluation_count,
        "eligible_count": eligible_count,
        "missing_months": derived_missing_months,
        "status_counts": status_counts,
        "latest_observation_month": latest_observation_label,
        "forecast_month": forecast_month_value,
        "months_since_observation": months_since_observation,
        "model_metrics": model_metrics,
        "selected_model": selected_model,
    }


def assess_prediction_reliability(experiment_report: Any) -> dict[str, Any]:
    """Assess evidence quality and limitations without modifying the experiment."""
    data = _validate_report(experiment_report)
    evaluation_count = data["evaluation_count"]
    status_counts = data["status_counts"]
    if data["eligible_count"] == 0:
        evidence_classification = "no_eligible_observations"
    elif status_counts["unverified_actual"] == data["eligible_count"]:
        evidence_classification = "unverified"
    elif status_counts["verified_actual"] == data["eligible_count"]:
        evidence_classification = "verified"
    else:
        evidence_classification = "mixed"

    missing_months = data["missing_months"]
    continuity_classification = "gaps_present" if missing_months else "complete"
    months_since_observation = data["months_since_observation"]
    if months_since_observation == 0:
        freshness_classification = "current"
    elif months_since_observation == 1:
        freshness_classification = "one_month_gap"
    elif months_since_observation <= 3:
        freshness_classification = "stale"
    else:
        freshness_classification = "very_stale"

    intervals_available = False
    if evaluation_count == 8:
        uncertainty_explanation = (
            "Only eight chronological backtest predictions are available, and "
            "the experiment supplies no validated prediction intervals. This "
            "sample does not establish predictive uncertainty; no confidence "
            "percentage, range, or safety margin is generated."
        )
    else:
        uncertainty_explanation = (
            "The experiment supplies no validated prediction intervals. This "
            "assessment does not infer a confidence percentage, prediction "
            "range, or safety margin from point predictions or evaluation metrics."
        )

    evaluation_classification = (
        "insufficient_evidence"
        if evaluation_count < MINIMUM_EVALUATION_PREDICTIONS
        else "evaluation_available"
    )
    adequacy_requirements = [
        {
            "requirement": "At least 10 chronological evaluation predictions",
            "satisfied": evaluation_count >= MINIMUM_EVALUATION_PREDICTIONS,
        },
        {
            "requirement": "All eligible observations are verified actual",
            "satisfied": evidence_classification == "verified",
        },
        {
            "requirement": "No calendar months are missing eligible observations",
            "satisfied": continuity_classification == "complete",
        },
        {
            "requirement": "Forecast is current or one month beyond the latest observation",
            "satisfied": freshness_classification
            in {"current", "one_month_gap"},
        },
        {
            "requirement": "Validated prediction intervals are available",
            "satisfied": intervals_available,
        },
    ]

    if evaluation_count < MINIMUM_EVALUATION_PREDICTIONS:
        overall_classification = "insufficient_evidence"
    elif all(item["satisfied"] for item in adequacy_requirements):
        overall_classification = "adequate_evidence"
    else:
        overall_classification = "limited_evidence"

    reasons: list[str] = []
    if evaluation_count < MINIMUM_EVALUATION_PREDICTIONS:
        reasons.append(
            f"Only {evaluation_count} chronological evaluation predictions "
            f"are available; at least {MINIMUM_EVALUATION_PREDICTIONS} are "
            "required for evaluation evidence."
        )
    else:
        reasons.append(
            f"{evaluation_count} chronological predictions meet the minimum "
            "evaluation sample count; this alone does not establish reliability."
        )
    if evidence_classification == "unverified":
        reasons.append(
            f"All {data['eligible_count']} eligible observations are "
            "unverified_actual; none is verified_actual."
        )
    elif evidence_classification == "mixed":
        reasons.append(
            "Eligible observations include both verified and unverified actual "
            "evidence."
        )
    elif evidence_classification == "no_eligible_observations":
        reasons.append("No eligible observations are available.")
    if missing_months:
        reasons.append(
            f"{len(missing_months)} calendar months have no eligible observation: "
            f"{', '.join(missing_months)}. No months were imputed."
        )
    if freshness_classification in {"stale", "very_stale"}:
        reasons.append(
            f"The forecast is {months_since_observation} months after the latest "
            f"eligible observation ({data['latest_observation_month']}); its "
            f"operational freshness category is {freshness_classification}."
        )
    if not intervals_available:
        reasons.append(
            "Validated prediction intervals are unavailable, so predictive "
            "uncertainty is not established."
        )
    if overall_classification == "adequate_evidence":
        reasons = [
            "All documented evaluation, verified-evidence, continuity, freshness, "
            "and interval requirements are satisfied; this is not a statistical "
            "significance claim or an accuracy guarantee."
        ]

    return {
        "source_experiment": {
            "name": data["experiment_name"],
            "version": data["experiment_version"],
            "source_sha256": data["source_sha256"],
        },
        "forecast_month": data["forecast_month"],
        "assessment_methodology": {
            "minimum_evaluation_predictions": MINIMUM_EVALUATION_PREDICTIONS,
            "evaluation_available_definition": (
                "At least 10 chronological evaluation predictions are present; "
                "this does not imply strong reliability."
            ),
            "adequate_evidence_requirements": [
                item["requirement"] for item in adequacy_requirements
            ],
            "freshness_categories_are_operational_warnings": True,
            "uses_system_clock": False,
            "accuracy_thresholds": None,
            "statistical_significance_claimed": False,
            "weighted_reliability_score": False,
        },
        "historical_evaluation": {
            "classification": evaluation_classification,
            "chronological_prediction_count": evaluation_count,
            "models": data["model_metrics"],
            "selected_model": data["selected_model"],
        },
        "evidence_quality": {
            "classification": evidence_classification,
            "eligible_observation_count": data["eligible_count"],
            "eligible_observation_counts_by_status": status_counts,
            "estimated_or_missing_training_observations": 0,
        },
        "data_continuity": {
            "classification": continuity_classification,
            "missing_months": missing_months,
            "missing_month_count": len(missing_months),
        },
        "data_freshness": {
            "classification": freshness_classification,
            "forecast_month": data["forecast_month"],
            "latest_eligible_observation_month": data[
                "latest_observation_month"
            ],
            "months_since_last_eligible_observation": months_since_observation,
            "category_note": (
                "Freshness categories are operational warning labels, not "
                "statistical guarantees."
            ),
        },
        "prediction_uncertainty": {
            "validated_prediction_intervals_available": intervals_available,
            "explanation": uncertainty_explanation,
        },
        "overall_assessment": {
            "classification": overall_classification,
            "reasons": reasons,
            "requirements": adequacy_requirements,
        },
    }
