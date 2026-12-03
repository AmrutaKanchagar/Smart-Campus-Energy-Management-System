"""Writers for local validation and import-preview artifacts."""

from __future__ import annotations

import csv
import json
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.services.dataset_validation import ValidationReport, build_import_preview


def _json_default(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    raise TypeError(f"Value of type {type(value).__name__} is not JSON serializable")


def write_validation_report(report: ValidationReport, path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = report.to_dict()
    payload["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
    with destination.open("w", encoding="utf-8", newline="\n") as output:
        json.dump(payload, output, indent=2, ensure_ascii=False, default=_json_default)
        output.write("\n")
    return destination


def write_import_preview(report: ValidationReport, path: str | Path) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    columns = (
        "record_type",
        "source_reference",
        "period_start",
        "period_end",
        "channel",
        "evidence_status",
        "eligible_for_database",
        "blockers",
        "payload",
    )
    with destination.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=columns)
        writer.writeheader()
        for item in build_import_preview(report):
            payload = dict(item["payload"])
            writer.writerow(
                {
                    **{
                        key: item.get(key)
                        for key in columns
                        if key not in {"blockers", "payload", "source_reference"}
                    },
                    "source_reference": payload.get("source_reference"),
                    "blockers": json.dumps(item["blockers"], ensure_ascii=False),
                    "payload": json.dumps(payload, ensure_ascii=False, default=_json_default),
                }
            )
    return destination
