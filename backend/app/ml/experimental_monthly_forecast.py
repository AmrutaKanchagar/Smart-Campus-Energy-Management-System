"""Chronological, exploratory forecasts of monthly net grid consumption."""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Any

from app.services.dataset_ingestion import read_dataset
from app.services.dataset_validation import (
    TOLERANCE,
    ValidationReport,
    _field_decimal,
    validate_dataset,
)

DEFAULT_INITIAL_TRAINING_WINDOW = 10
MINIMUM_EVALUATION_PREDICTIONS_FOR_ALTERNATIVE = 10
OUTPUT_QUANTUM = Decimal("0.01")
PERSISTENCE = "persistence_baseline"
MOVING_AVERAGE = "three_observation_moving_average"
LINEAR_REGRESSION = "calendar_month_linear_regression"
MODEL_NAMES = (PERSISTENCE, MOVING_AVERAGE, LINEAR_REGRESSION)
FORECAST_MONTH = date(2026, 11, 1)


@dataclass(frozen=True, slots=True)
class Observation:
    period_start: date
    month_index: int
    net_consumption_kwh: Decimal
    source_reference: str
    evidence_status: str


@dataclass(frozen=True, slots=True)
class EvaluationPrediction:
    actual_month: date
    months_since_previous_eligible_observation: int
    source_reference: str
    actual_kwh: Decimal
    predictions: dict[str, Decimal]


def _month_index(value: date) -> int:
    return value.year * 12 + value.month - 1


def _month_from_index(value: int) -> date:
    year, month_index = divmod(value, 12)
    return date(year, month_index + 1, 1)


def _round_output(value: Decimal | None) -> float | None:
    if value is None:
        return None
    return float(value.quantize(OUTPUT_QUANTUM, rounding=ROUND_HALF_UP))


def _format_output(value: Decimal) -> str:
    return format(value.quantize(OUTPUT_QUANTUM, rounding=ROUND_HALF_UP), "f")


def eligible_observations(report: ValidationReport) -> list[Observation]:
    """Extract eligible target observations after checking source reconciliation."""
    observations: list[Observation] = []
    for record in report.records:
        if not record.exploratory_training_eligible:
            continue

        import_kwh = _field_decimal(record.source, "Import Units (kWh)")
        export_kwh = _field_decimal(record.source, "Export Units (kWh)")
        target_kwh = _field_decimal(record.source, "Net Consumption (kWh)")
        if (
            record.period_start is None
            or import_kwh is None
            or export_kwh is None
            or target_kwh is None
        ):
            raise ValueError(
                "An exploratory-eligible record is missing a required forecast value: "
                f"{record.source.source_reference}"
            )

        difference = target_kwh - (import_kwh - export_kwh)
        if abs(difference) > TOLERANCE:
            raise ValueError(
                "An exploratory-eligible target does not reconcile with import minus "
                f"export within {TOLERANCE}: {record.source.source_reference}"
            )

        observations.append(
            Observation(
                period_start=record.period_start,
                month_index=_month_index(record.period_start),
                net_consumption_kwh=target_kwh,
                source_reference=record.source.source_reference,
                evidence_status=record.evidence_status,
            )
        )

    observations.sort(key=lambda item: item.period_start)
    month_indexes = [item.month_index for item in observations]
    if len(month_indexes) != len(set(month_indexes)):
        raise ValueError("Eligible observations contain duplicate calendar months")
    return observations


def _linear_regression_prediction(
    history: list[Observation], target_month_index: int
) -> Decimal:
    count = Decimal(len(history))
    mean_x = Decimal(sum(item.month_index for item in history)) / count
    mean_y = sum(
        (item.net_consumption_kwh for item in history), Decimal(0)
    ) / count
    variance_x = sum(
        (Decimal(item.month_index) - mean_x) ** 2 for item in history
    )
    if variance_x == 0:
        return mean_y
    covariance = sum(
        (Decimal(item.month_index) - mean_x)
        * (item.net_consumption_kwh - mean_y)
        for item in history
    )
    slope = covariance / variance_x
    return mean_y + slope * (Decimal(target_month_index) - mean_x)


def _predict(
    history: list[Observation], target_month_index: int
) -> dict[str, Decimal]:
    if not history:
        raise ValueError("At least one earlier observation is required to forecast")
    recent = history[-3:]
    moving_average = sum(
        (item.net_consumption_kwh for item in recent), Decimal(0)
    ) / Decimal(len(recent))
    return {
        PERSISTENCE: history[-1].net_consumption_kwh,
        MOVING_AVERAGE: moving_average,
        LINEAR_REGRESSION: _linear_regression_prediction(
            history, target_month_index
        ),
    }


def _evaluate(
    observations: list[Observation], initial_training_window: int
) -> list[EvaluationPrediction]:
    predictions: list[EvaluationPrediction] = []
    for index in range(initial_training_window, len(observations)):
        history = observations[:index]
        actual = observations[index]
        predictions.append(
            EvaluationPrediction(
                actual_month=actual.period_start,
                months_since_previous_eligible_observation=(
                    actual.month_index - history[-1].month_index
                ),
                source_reference=actual.source_reference,
                actual_kwh=actual.net_consumption_kwh,
                predictions=_predict(history, actual.month_index),
            )
        )
    return predictions


def _metrics(
    rows: list[EvaluationPrediction], model_name: str
) -> dict[str, Any]:
    if not rows:
        return {
            "n_predictions": 0,
            "mae_kwh": None,
            "rmse_kwh": None,
            "mape_percent": None,
            "mape_defined_predictions": 0,
            "zero_actuals_excluded_from_mape": 0,
        }

    errors = [
        row.predictions[model_name] - row.actual_kwh for row in rows
    ]
    absolute_errors = [abs(error) for error in errors]
    mae = sum(absolute_errors, Decimal(0)) / Decimal(len(rows))
    rmse = (
        sum((error**2 for error in errors), Decimal(0)) / Decimal(len(rows))
    ).sqrt()
    mape_values = [
        abs(error) / abs(row.actual_kwh) * Decimal(100)
        for error, row in zip(errors, rows)
        if row.actual_kwh != 0
    ]
    mape = (
        sum(mape_values, Decimal(0)) / Decimal(len(mape_values))
        if mape_values
        else None
    )
    return {
        "n_predictions": len(rows),
        "mae_kwh": _round_output(mae),
        "rmse_kwh": _round_output(rmse),
        "mape_percent": _round_output(mape),
        "mape_defined_predictions": len(mape_values),
        "zero_actuals_excluded_from_mape": len(rows) - len(mape_values),
    }


def _compare_models(
    rows: list[EvaluationPrediction],
) -> dict[str, dict[str, Any]]:
    metrics = {name: _metrics(rows, name) for name in MODEL_NAMES}
    persistence = metrics[PERSISTENCE]
    comparisons: dict[str, dict[str, Any]] = {}
    for name in MODEL_NAMES:
        current = metrics[name]
        if name == PERSISTENCE:
            mae_improvement = 0.0 if current["mae_kwh"] is not None else None
            rmse_improvement = 0.0 if current["rmse_kwh"] is not None else None
            mape_improvement = (
                0.0 if current["mape_percent"] is not None else None
            )
            lower_mae_and_rmse = False
        elif current["mae_kwh"] is None:
            mae_improvement = None
            rmse_improvement = None
            mape_improvement = None
            lower_mae_and_rmse = False
        else:
            mae_improvement = (
                round(persistence["mae_kwh"] - current["mae_kwh"], 2)
                if persistence["mae_kwh"] is not None
                else None
            )
            rmse_improvement = (
                round(persistence["rmse_kwh"] - current["rmse_kwh"], 2)
                if persistence["rmse_kwh"] is not None
                else None
            )
            mape_improvement = (
                round(
                    persistence["mape_percent"] - current["mape_percent"], 2
                )
                if persistence["mape_percent"] is not None
                and current["mape_percent"] is not None
                else None
            )
            lower_mae_and_rmse = (
                mae_improvement is not None
                and rmse_improvement is not None
                and mae_improvement > 0
                and rmse_improvement > 0
            )
        comparisons[name] = {
            **current,
            "mae_improvement_vs_persistence_kwh": mae_improvement,
            "rmse_improvement_vs_persistence_kwh": rmse_improvement,
            "mape_improvement_vs_persistence_percentage_points": mape_improvement,
            "beats_persistence_on_mae_and_rmse": lower_mae_and_rmse,
        }
    return comparisons


def _select_model(
    metrics: dict[str, dict[str, Any]],
) -> tuple[str, str]:
    evaluated_predictions = metrics[PERSISTENCE]["n_predictions"]
    if evaluated_predictions < MINIMUM_EVALUATION_PREDICTIONS_FOR_ALTERNATIVE:
        return (
            PERSISTENCE,
            "Retained persistence: chronological evaluation has "
            f"{evaluated_predictions} predictions, fewer than the "
            f"{MINIMUM_EVALUATION_PREDICTIONS_FOR_ALTERNATIVE} required to consider "
            "an alternative reliable.",
        )

    alternatives = [
        name
        for name in (MOVING_AVERAGE, LINEAR_REGRESSION)
        if metrics[name]["beats_persistence_on_mae_and_rmse"]
    ]
    if not alternatives:
        return (
            PERSISTENCE,
            "Retained persistence: no alternative improved both chronological MAE "
            "and RMSE.",
        )
    selected = min(
        alternatives,
        key=lambda name: (
            metrics[name]["mae_kwh"],
            metrics[name]["rmse_kwh"],
            MODEL_NAMES.index(name),
        ),
    )
    return (
        selected,
        "Selected the alternative with the lowest chronological MAE among models "
        "that strictly improve both MAE and RMSE over persistence.",
    )


def _calendar_gaps(observations: list[Observation]) -> list[str]:
    if not observations:
        return []
    observed_months = {item.month_index for item in observations}
    first, last = observations[0].month_index, observations[-1].month_index
    return [
        _month_from_index(index).strftime("%Y-%m")
        for index in range(first, last + 1)
        if index not in observed_months
    ]


def build_experiment_report(
    validation_report: ValidationReport,
    *,
    initial_training_window: int = DEFAULT_INITIAL_TRAINING_WINDOW,
    forecast_month: date = FORECAST_MONTH,
) -> tuple[dict[str, Any], list[EvaluationPrediction]]:
    """Build the report and chronological forecasts without writing any files."""
    if initial_training_window < 3:
        raise ValueError("The initial training window must be at least three")
    observations = eligible_observations(validation_report)
    if len(observations) < 3:
        raise ValueError("At least three eligible observations are required")
    if forecast_month.day != 1:
        raise ValueError("Forecast month must be the first day of a calendar month")
    if forecast_month <= observations[-1].period_start:
        raise ValueError("Forecast month must be later than the latest eligible month")

    evaluation_rows = _evaluate(observations, initial_training_window)
    model_metrics = _compare_models(evaluation_rows)
    selected_model, selection_reason = _select_model(model_metrics)
    forecast_index = _month_index(forecast_month)
    forecast_predictions = _predict(observations, forecast_index)
    training_observation_rows = [
        {
            "period_start": item.period_start.isoformat(),
            "month": item.period_start.strftime("%Y-%m"),
            "net_consumption_kwh": _round_output(item.net_consumption_kwh),
            "source_reference": item.source_reference,
            "evidence_status": item.evidence_status,
        }
        for item in observations
    ]
    report: dict[str, Any] = {
        "experiment": {
            "name": "experimental_monthly_net_grid_consumption_forecast",
            "version": 1,
            "status": "experimental_unverified_data",
            "target": "Net Consumption (kWh)",
            "target_units": "kWh",
            "target_definition": (
                "Source net consumption, used only after reconciliation with "
                "import minus export within the existing validation tolerance."
            ),
            "reconciliation_tolerance_kwh": str(TOLERANCE),
            "source": {
                "path": validation_report.source_path,
                "sha256": validation_report.source_sha256,
                "format": validation_report.source_format,
                "sheet": validation_report.source_sheet,
            },
            "data_status": "unverified exploratory monthly observations",
            "eligible_observation_count": len(observations),
            "input_record_count": len(validation_report.records),
            "excluded_record_count": (
                len(validation_report.records) - len(observations)
            ),
            "initial_training_window_observations": initial_training_window,
            "chronological_evaluation_prediction_count": len(evaluation_rows),
            "minimum_evaluation_predictions_for_alternative": (
                MINIMUM_EVALUATION_PREDICTIONS_FOR_ALTERNATIVE
            ),
            "calendar_months_without_an_eligible_observation": _calendar_gaps(
                observations
            ),
            "feature_policy": {
                "persistence_baseline": "Most recent earlier eligible target value.",
                "three_observation_moving_average": (
                    "Mean of the last three earlier eligible observations; no "
                    "calendar months are inserted or imputed."
                ),
                "calendar_month_linear_regression": (
                    "Ordinary least squares on actual calendar-month index and "
                    "earlier eligible target values only."
                ),
                "excluded_predictors": [
                    "Solar generation",
                    "Bill amounts",
                ],
            },
        },
        "eligible_observations": training_observation_rows,
        "model_comparison": model_metrics,
        "selection": {
            "model_name": selected_model,
            "reason": selection_reason,
            "rule": (
                "An alternative requires at least "
                f"{MINIMUM_EVALUATION_PREDICTIONS_FOR_ALTERNATIVE} chronological "
                "predictions and strictly lower MAE and RMSE than persistence; "
                "otherwise retain persistence."
            ),
        },
        "future_forecast": {
            "forecast_month": forecast_month.strftime("%Y-%m"),
            "forecast_period_start": forecast_month.isoformat(),
            "target": "Net Consumption (kWh)",
            "predicted_kwh": _round_output(
                forecast_predictions[selected_model]
            ),
            "model_name": selected_model,
            "training_observation_count": len(observations),
            "last_training_month": observations[-1].period_start.strftime(
                "%Y-%m"
            ),
            "months_since_last_eligible_observation": (
                forecast_index - observations[-1].month_index
            ),
            "status": "experimental_unverified_data_not_for_operations",
        },
        "production_separation": {
            "approved_production_model": False,
            "production_promotion": False,
            "model_artifact_saved": False,
            "database_writes": 0,
            "automatic_retraining": False,
        },
        "limitations": [
            "Eligible records are actual bill-backed records but remain unverified.",
            "The dataset is small and contains calendar-month gaps; missing months "
            "were not filled or treated as observed.",
            "The expanding-window holdout is small and does not establish robust "
            "generalization or seasonal stability.",
            "The linear model has only a calendar-time feature; weather, occupancy, "
            "campus schedules, tariff changes, and operational changes are not modeled.",
            "Solar generation and bill amounts are intentionally not predictors.",
            "No prediction intervals or operational safety margins are estimated.",
            "The forecast is experimental and must not be used for operational "
            "decisions or treated as an approved production prediction.",
        ],
    }
    return report, evaluation_rows


def write_evaluation_csv(
    path: str | Path, rows: list[EvaluationPrediction]
) -> None:
    fieldnames = [
        "actual_month",
        "months_since_previous_eligible_observation",
        "source_reference",
        "actual_net_consumption_kwh",
        *(f"{name}_predicted_kwh" for name in MODEL_NAMES),
    ]
    output_path = Path(path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "actual_month": row.actual_month.strftime("%Y-%m"),
                    "months_since_previous_eligible_observation": (
                        row.months_since_previous_eligible_observation
                    ),
                    "source_reference": row.source_reference,
                    "actual_net_consumption_kwh": _format_output(row.actual_kwh),
                    **{
                        f"{name}_predicted_kwh": _format_output(
                            row.predictions[name]
                        )
                        for name in MODEL_NAMES
                    },
                }
            )


def run_experiment(
    source_path: str | Path,
    report_path: str | Path,
    evaluation_csv_path: str | Path,
    *,
    initial_training_window: int = DEFAULT_INITIAL_TRAINING_WINDOW,
    forecast_month: date = FORECAST_MONTH,
) -> dict[str, Any]:
    """Read, validate, evaluate and write this explicit experiment's outputs."""
    validation_report = validate_dataset(read_dataset(source_path))
    experiment_report, evaluation_rows = build_experiment_report(
        validation_report,
        initial_training_window=initial_training_window,
        forecast_month=forecast_month,
    )
    output_path = Path(report_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(experiment_report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    write_evaluation_csv(evaluation_csv_path, evaluation_rows)
    return experiment_report


def _default_paths() -> tuple[Path, Path, Path]:
    repository_root = Path(__file__).resolve().parents[3]
    return (
        repository_root / "dataset/raw/Electricity_Bills_Jan2025_Oct2026.xlsx",
        repository_root / "reports/experimental_monthly_net_consumption.json",
        repository_root
        / "reports/experimental_monthly_net_consumption_evaluation.csv",
    )


def main(argv: list[str] | None = None) -> int:
    default_source, default_report, default_csv = _default_paths()
    parser = argparse.ArgumentParser(
        description="Run the explicit experimental monthly consumption forecast."
    )
    parser.add_argument("--input", type=Path, default=default_source)
    parser.add_argument("--report", type=Path, default=default_report)
    parser.add_argument("--evaluation-csv", type=Path, default=default_csv)
    parser.add_argument(
        "--initial-training-window",
        type=int,
        default=DEFAULT_INITIAL_TRAINING_WINDOW,
    )
    args = parser.parse_args(argv)
    report = run_experiment(
        args.input,
        args.report,
        args.evaluation_csv,
        initial_training_window=args.initial_training_window,
    )
    forecast = report["future_forecast"]
    print(
        f"Experimental forecast: {forecast['forecast_month']} "
        f"{forecast['predicted_kwh']} kWh using {forecast['model_name']}"
    )
    print(
        "Chronological evaluation predictions: "
        f"{report['experiment']['chronological_evaluation_prediction_count']}"
    )
    print("Database writes: none; production model promotion: none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
