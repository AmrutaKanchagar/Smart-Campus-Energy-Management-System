"""Read-only dashboard API using the existing college dataset pipeline."""

from pathlib import Path

from flask import Blueprint, jsonify

from app.services.dataset_ingestion import read_dataset
from app.services.dataset_validation import validate_dataset
from app.services.energy_calculations import calculate_energy_report

dashboard_bp = Blueprint("dashboard", __name__)

DATASET_PATH = (
    Path(__file__).resolve().parents[3]
    / "dataset"
    / "raw"
    / "Electricity_Bills_Jan2025_Oct2026.xlsx"
)


@dashboard_bp.get("/overview")
def dashboard_overview():
    if not DATASET_PATH.is_file():
        return jsonify({
            "status": "error",
            "message": "College electricity dataset was not found.",
        }), 404

    try:
        dataset = read_dataset(DATASET_PATH, sheet_name="Bill Details")
        validation = validate_dataset(dataset)
        report = calculate_energy_report(validation)

        monthly_records = []

        for record in report["records"]:
            calculated = record["calculated"]
            grid = calculated["grid"]
            solar = calculated["solar_generation"]

            monthly_records.append({
                "period_start": record["period_start"],
                "period_end": record["period_end"],
                "evidence_status": record["evidence_status"],
                "validation_status": record["validation_status"],
                "calculation_status": record["calculation_status"],
                "import_kwh": grid["import"].get(
                    "calculated_consumption_kwh"
                ),
                "export_kwh": grid["export"].get(
                    "calculated_consumption_kwh"
                ),
                "net_kwh": grid.get("net_grid_consumption_kwh"),
                "solar_kwh": solar.get("calculated_generation_kwh"),
                "warnings": record["warnings"],
                "validation_findings": record["validation_findings"],
            })

        return jsonify({
            "status": "ok",
            "source": report["source"],
            "summary": report["summary"],
            "totals_by_evidence_status": (
                report["calculated_totals_by_evidence_status"]
            ),
            "records": monthly_records,
            "validation_findings": report["validation_findings"],
            "data_policy": {
                "database_writes": False,
                "production_training_approved": False,
                "unverified_records_are_not_verified_actual": True,
            },
        })

    except (OSError, ValueError) as exc:
        return jsonify({
            "status": "error",
            "message": str(exc),
        }), 422
