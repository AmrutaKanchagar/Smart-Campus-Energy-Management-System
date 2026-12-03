"""Transaction-safe import into the campus energy staging tables."""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import text

from app.database.connection import db
from app.services.database_import import build_database_dry_run
from app.services.dataset_validation import ValidationReport


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _batch_validation_counts(summary: dict[str, Any]) -> dict[str, int]:
    """Map validation classifications to staging batch counters."""
    return {
        "accepted": int(summary["valid_records"]),
        "review": int(summary["records_requiring_review"]),
        "rejected": int(summary["rejected_records"]),
        "estimated": int(summary["estimated_records"]),
    }


def execute_staging_import(
    report: ValidationReport,
    engine: Any | None = None,
) -> dict[str, Any]:
    """
    Preserve source rows, numeric channels, findings and a pending
    college cross-check attestation in one transaction.

    This is NOT production verification or training approval.
    """
    preview = build_database_dry_run(report)
    source = preview["source"]
    summary = preview["validation_summary"]
    candidates = preview["monthly_energy_candidates"]

    if not report.records:
        raise ValueError("Cannot import an empty source dataset.")

    if any(item["database_value"] is None for item in candidates):
        raise ValueError("A numeric candidate cannot fit DECIMAL(18,4).")

    # Tests may inject an isolated fake engine; production defaults to MySQL.
    active_engine = engine if engine is not None else db.engine

    with active_engine.begin() as connection:
        # Register the source by content hash. Repeated imports reuse its ID.
        connection.execute(
            text("""
                INSERT INTO data_sources (
                    source_filename, source_path, source_sha256,
                    source_format, source_sheet, parser_metadata
                )
                VALUES (
                    :filename, :path, :sha256,
                    :format, :sheet, CAST(:metadata AS JSON)
                )
                ON DUPLICATE KEY UPDATE id = LAST_INSERT_ID(id)
            """),
            {
                "filename": report.source_path.split("/")[-1],
                "path": report.source_path,
                "sha256": report.source_sha256,
                "format": report.source_format,
                "sheet": report.source_sheet,
                "metadata": _json(report.source_metadata),
            },
        )

        source_row = connection.execute(
            text("""
                SELECT id FROM data_sources
                WHERE source_sha256 = :sha256
                FOR UPDATE
            """),
            {"sha256": report.source_sha256},
        ).mappings().one()

        source_id = source_row["id"]
        idempotency_key = source["idempotency_key_for_future_approved_import"]

        existing = connection.execute(
            text("""
                SELECT id, batch_status
                FROM import_batches
                WHERE data_source_id = :source_id
                  AND idempotency_key = :idempotency_key
                FOR UPDATE
            """),
            {
                "source_id": source_id,
                "idempotency_key": idempotency_key,
            },
        ).mappings().first()

        if existing:
            return {
                "status": "already_imported",
                "import_batch_id": existing["id"],
                "batch_status": existing["batch_status"],
                "new_records_written": 0,
            }

        batch_result = connection.execute(
            text("""
                INSERT INTO import_batches (
                    data_source_id, idempotency_key,
                    batch_status, import_mode,
                    total_records, accepted_records,
                    review_records, rejected_records,
                    estimated_records, summary
                )
                VALUES (
                    :source_id, :idempotency_key,
                    'validating', 'approved_import',
                    :total, :accepted, :review, :rejected,
                    :estimated, CAST(:summary AS JSON)
                )
            """),
            {
                "source_id": source_id,
                "idempotency_key": idempotency_key,
                "total": len(report.records),
                **_batch_validation_counts(summary),
                "summary": _json({
                    "purpose": "controlled_staging_import",
                    "write_scope": "staging_only",
                    "production_data_approved": False,
                    "validation_summary": summary,
                    "production_training_approved": False,
                    "verified_actual_records": 0,
                }),
            },
        )
        batch_id = batch_result.lastrowid

        # Preserve each original monthly source row and its validation evidence.
        for record in report.records:
            connection.execute(
                text("""
                    INSERT INTO source_monthly_records (
                        import_batch_id, source_reference,
                        period_start, period_end, month_label,
                        evidence_status, validation_status,
                        exploratory_training_status, missing_fields,
                        original_row_json, formula_values_json,
                        calculated_values_json, validation_details_json
                    )
                    VALUES (
                        :batch_id, :reference,
                        :period_start, :period_end, :month_label,
                        :evidence, :validation, :training,
                        CAST(:missing AS JSON),
                        CAST(:original AS JSON),
                        CAST(:formulas AS JSON),
                        CAST(:calculated AS JSON),
                        CAST(:details AS JSON)
                    )
                """),
                {
                    "batch_id": batch_id,
                    "reference": record.source.source_reference,
                    "period_start": record.period_start,
                    "period_end": record.period_end,
                    "month_label": str(record.source.value("Month") or ""),
                    "evidence": record.evidence_status,
                    "validation": record.validation_status,
                    "training": record.exploratory_training_status,
                    "missing": _json(record.missing_fields),
                    "original": _json(record.source.raw_values),
                    "formulas": _json(record.source.formulas),
                    "calculated": _json(record.source.calculated_values),
                    "details": _json({
                        "findings": [
                            {
                                "code": item.code,
                                "severity": item.severity,
                                "message": item.message,
                                "fields": item.fields,
                                "values": item.values,
                            }
                            for item in record.findings
                        ],
                        "exploratory_training_reasons":
                            record.exploratory_training_reasons,
                    }),
                },
            )

        # Preserve all reported numeric channels, without promoting evidence.
        for item in candidates:
            connection.execute(
                text("""
                    INSERT INTO monthly_energy_records (
                        import_batch_id, source_reference,
                        period_start, period_end, channel, value,
                        evidence_status, validation_status,
                        exploratory_training_status,
                        eligible_for_database, original_values
                    )
                    VALUES (
                        :batch_id, :reference,
                        :period_start, :period_end, :channel,
                        :value, :evidence, :validation,
                        :training, FALSE, CAST(:original AS JSON)
                    )
                """),
                {
                    "batch_id": batch_id,
                    "reference": item["source_reference"],
                    "period_start": item["period_start"],
                    "period_end": item["period_end"],
                    "channel": item["channel"],
                    "value": item["database_value"],
                    "evidence": item["evidence_status"],
                    "validation": item["validation_status"],
                    "training": item["exploratory_training_status"],
                    "original": _json({
                        "original_value": item["original_value"],
                        "source_value": item["value"],
                        "unit": "kWh",
                    }),
                },
            )

        # Preserve dataset-level quality findings.
        for finding in report.findings:
            connection.execute(
                text("""
                    INSERT INTO data_quality_findings (
                        import_batch_id, source_reference,
                        finding_code, severity, message,
                        affected_fields, finding_values
                    )
                    VALUES (
                        :batch_id, :reference, :code, :severity,
                        :message, CAST(:fields AS JSON),
                        CAST(:values AS JSON)
                    )
                """),
                {
                    "batch_id": batch_id,
                    "reference": finding.source_reference,
                    "code": finding.code,
                    "severity": finding.severity,
                    "message": finding.message,
                    "fields": _json(finding.fields),
                    "values": _json(finding.values),
                },
            )

        # This is a pending attestation, not independent bill verification.
        connection.execute(
            text("""
                INSERT INTO verification_attestations (
                    import_batch_id, attestation_type,
                    attestation_status, evidence_basis,
                    reviewer_name, attested_at, notes
                )
                VALUES (
                    :batch_id, 'college_record_cross_check',
                    'pending_review', :evidence,
                    NULL, NULL, :notes
                )
            """),
            {
                "batch_id": batch_id,
                "evidence": (
                    "Workbook values were cross-checked against original "
                    "college records, as reported by the project owner. "
                    "This does not independently establish original utility "
                    "bill verification or physical meter identity."
                ),
                "notes": (
                    "Reviewer and attestation date remain unassigned. "
                    "Original bill verification is a separate review."
                ),
            },
        )

        connection.execute(
            text("""
                UPDATE import_batches
                SET batch_status = 'completed',
                    completed_at = CURRENT_TIMESTAMP
                WHERE id = :batch_id
            """),
            {"batch_id": batch_id},
        )

    return {
        "status": "completed",
        "import_batch_id": batch_id,
        "source_records_written": len(report.records),
        "monthly_energy_records_written": len(candidates),
        "quality_findings_written": len(report.findings),
        "attestation_status": "pending_review",
        "staging_only": True,
        "eligible_for_database": False,
        "production_data_approved": False,
        "production_training_approved": False,
    }
