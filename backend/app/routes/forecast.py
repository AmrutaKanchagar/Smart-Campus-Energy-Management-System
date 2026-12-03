"""Read-only experimental monthly energy forecast API."""

from datetime import date
from pathlib import Path

from flask import Blueprint, jsonify

from app.services.dataset_ingestion import read_dataset
from app.services.dataset_validation import validate_dataset
from app.ml.experimental_monthly_forecast import build_experiment_report

forecast_bp = Blueprint("forecast", __name__)

DATASET_PATH = (
    Path(__file__).resolve().parents[3]
    / "dataset"
    / "raw"
    / "Electricity_Bills_Jan2025_Oct2026.xlsx"
)


@forecast_bp.get("/experimental")
def experimental_forecast():
    if not DATASET_PATH.is_file():
        return jsonify({
            "status": "error",
            "message": "College electricity dataset was not found.",
        }), 404

    try:
        dataset = read_dataset(DATASET_PATH, sheet_name="Bill Details")
        validation = validate_dataset(dataset)

        report, _ = build_experiment_report(
            validation,
            forecast_month=date(2026, 11, 1),
        )

        return jsonify({
            "status": "ok",
            "report": report,
            "policy": {
                "classification": "Experimental — unverified data",
                "forecast_month": "2026-11",
                "operational_use": False,
                "production_training_approved": False,
                "production_promotion": False,
                "model_artifact_saved": False,
                "database_writes": 0,
                "experiment_files_written": False,
            },
        })

    except (OSError, ValueError) as exc:
        return jsonify({
            "status": "error",
            "message": str(exc),
        }), 422
