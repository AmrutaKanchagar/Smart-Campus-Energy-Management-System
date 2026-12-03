"""Command-line entry point for read-only spreadsheet/CSV validation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.services.dataset_ingestion import DatasetIngestionError, read_dataset
from app.services.dataset_preview import write_import_preview, write_validation_report
from app.services.dataset_validation import validate_dataset

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SOURCE = REPOSITORY_ROOT / "dataset/raw/Electricity_Bills_Jan2025_Oct2026.xlsx"
DEFAULT_REPORT = REPOSITORY_ROOT / "reports/phase2a_validation.json"
DEFAULT_PREVIEW = REPOSITORY_ROOT / "reports/phase2a_import_preview.csv"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate an Excel or CSV energy dataset without writing to MySQL."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--sheet", default="Bill Details")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    parser.add_argument("--preview", type=Path, default=DEFAULT_PREVIEW)
    args = parser.parse_args(argv)

    try:
        dataset = read_dataset(args.input, sheet_name=args.sheet)
        report = validate_dataset(dataset)
        report_path = write_validation_report(report, args.report)
        preview_path = write_import_preview(report, args.preview)
    except (DatasetIngestionError, OSError) as exc:
        print(f"Dataset validation failed: {exc}", file=sys.stderr)
        return 2

    summary = report.to_dict()["summary"]
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    print(f"Validation report: {report_path}")
    print(f"Import preview: {preview_path}")
    print("Database writes: none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
