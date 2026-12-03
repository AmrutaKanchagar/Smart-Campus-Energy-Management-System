"""Read-only database import planning for validated campus energy datasets."""

from __future__ import annotations

import hashlib
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import text

from app.database.connection import db
from app.services.dataset_validation import (
    ValidationReport,
    build_import_preview,
)

CHANNEL_FIELDS = {
    "import": "Import Units (kWh)",
    "export": "Export Units (kWh)",
    "net_consumption": "Net Consumption (kWh)",
    "solar_generation": "Solar Generated (kWh)",
}


def _numeric_value(value: Any) -> str | None:
    """Return a finite numeric source value without changing its precision."""
    if value is None or isinstance(value, bool):
        return None

    try:
        if isinstance(value, str):
            value = value.strip().replace(",", "")
            if not value:
                return None

        number = Decimal(str(value))
        if not number.is_finite():
            return None

        return format(number, "f")
    except (InvalidOperation, ValueError, TypeError):
        return None


def _database_numeric_value(value: Any) -> str | None:
    """Return a finite value quantized to the database DECIMAL(18,4) scale."""
    original = _numeric_value(value)
    if original is None:
        return None

    try:
        number = Decimal(original)
        normalized = number.quantize(Decimal("0.0001"))

        # DECIMAL(18,4) supports at most 14 integer digits.
        if normalized.copy_abs() >= Decimal("100000000000000"):
            return None

        return format(normalized, ".4f")
    except (InvalidOperation, ValueError):
        return None


def _database_source_status(source_sha256: str) -> dict[str, Any]:
    """Inspect existing source and batch metadata using SELECT statements only."""
    with db.engine.connect() as connection:
        source = connection.execute(
            text("""
                SELECT id, source_filename, source_sha256
                FROM data_sources
                WHERE source_sha256 = :source_sha256
            """),
            {"source_sha256": source_sha256},
        ).mappings().first()

        if source is None:
            return {
                "source_already_registered": False,
                "existing_source_id": None,
                "existing_batches": [],
            }

        batches = connection.execute(
            text("""
                SELECT id, batch_status, import_mode, started_at
                FROM import_batches
                WHERE data_source_id = :source_id
                ORDER BY id
            """),
            {"source_id": source["id"]},
        ).mappings().all()

        return {
            "source_already_registered": True,
            "existing_source_id": source["id"],
            "existing_batches": [
                {
                    "id": row["id"],
                    "status": row["batch_status"],
                    "mode": row["import_mode"],
                    "started_at": (
                        row["started_at"].isoformat()
                        if row["started_at"] else None
                    ),
                }
                for row in batches
            ],
        }


def build_database_dry_run(report: ValidationReport) -> dict[str, Any]:
    """Build an import plan without inserting or modifying database records."""
    preview = build_import_preview(report)

    channel_counts = {channel: 0 for channel in CHANNEL_FIELDS}
    channel_candidates = []

    for record in report.records:
        for channel, field_name in CHANNEL_FIELDS.items():
            value = _numeric_value(record.source.value(field_name))
            if value is None:
                continue

            channel_counts[channel] += 1
            channel_candidates.append({
                "source_reference": record.source.source_reference,
                "period_start": (
                    record.period_start.isoformat()
                    if record.period_start else None
                ),
                "period_end": (
                    record.period_end.isoformat()
                    if record.period_end else None
                ),
                "channel": channel,
                "value": value,
                "original_value": value,
                "database_value": _database_numeric_value(
                    record.source.value(field_name)
                ),
                "evidence_status": record.evidence_status,
                "validation_status": record.validation_status,
                "exploratory_training_status": (
                    "eligible"
                    if record.exploratory_training_eligible
                    else "excluded"
                ),
                "eligible_for_database": False,
            })

    preview_counts = {}
    for item in preview:
        record_type = item["record_type"]
        preview_counts[record_type] = preview_counts.get(record_type, 0) + 1

    source_status = _database_source_status(report.source_sha256)

    idempotency_key = hashlib.sha256(
        f"{report.source_sha256}:approved-import-v1".encode("utf-8")
    ).hexdigest()

    return {
        "mode": "dry_run",
        "source": {
            "path": report.source_path,
            "sha256": report.source_sha256,
            "format": report.source_format,
            "sheet": report.source_sheet,
            "idempotency_key_for_future_approved_import": idempotency_key,
            **source_status,
        },
        "validation_summary": report.to_dict()["summary"],
        "monthly_energy_channel_counts": channel_counts,
        "monthly_energy_candidate_count": len(channel_candidates),
        "monthly_energy_candidates": channel_candidates,
        "existing_import_preview_counts": preview_counts,
        "college_cross_check_attestation": {
            "attestation_type": "college_record_cross_check",
            "attestation_status": "pending_review",
            "status": "draft_pending_batch",
            "evidence_basis": (
                "Workbook values were cross-checked against original "
                "college records, as reported by the project owner. "
                "This does not independently establish original utility "
                "bill verification or physical meter identity."
            ),
            "reviewer_name": None,
            "attested_at": None,
            "database_write_performed": False,
        },
        "safety": {
            "database_writes_performed": False,
            "source_records_inserted": 0,
            "monthly_energy_records_inserted": 0,
            "quality_findings_inserted": 0,
            "production_training_approved": False,
            "estimated_records_promoted": False,
            "unverified_records_promoted": False,
        },
    }
