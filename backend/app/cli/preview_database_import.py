"""Generate a read-only database import dry-run report."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app import create_app
from app.services.dataset_ingestion import read_dataset
from app.services.dataset_validation import validate_dataset
from app.services.database_import import build_database_dry_run


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Preview a campus energy dataset database import."
    )
    parser.add_argument(
        "--input",
        default="../dataset/raw/Electricity_Bills_Jan2025_Oct2026.xlsx",
        help="Path to the source Excel or CSV file.",
    )
    parser.add_argument(
        "--output",
        default="../reports/phase2a_database_dry_run.json",
        help="Path for the local JSON dry-run report.",
    )
    parser.add_argument(
        "--sheet",
        default="Bill Details",
        help="Excel worksheet name.",
    )
    args = parser.parse_args()

    input_path = Path(args.input).expanduser().resolve()
    output_path = Path(args.output).expanduser().resolve()

    if not input_path.is_file():
        parser.error(f"Input dataset not found: {input_path}")

    print("Reading source dataset...")
    dataset = read_dataset(str(input_path), sheet_name=args.sheet)

    print("Validating source records...")
    validation_report = validate_dataset(dataset)

    print("Checking database metadata and building dry-run...")
    app = create_app()

    with app.app_context():
        dry_run = build_database_dry_run(validation_report)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(dry_run, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )

    print("\n========== DATABASE IMPORT DRY-RUN ==========")
    print(f"Input: {input_path}")
    print(f"Report: {output_path}")
    print(f"Mode: {dry_run['mode']}")
    print(
        "Source already registered: "
        f"{dry_run['source']['source_already_registered']}"
    )
    print(
        "Monthly energy candidates: "
        f"{dry_run['monthly_energy_candidate_count']}"
    )
    print(f"Validation summary: {dry_run['validation_summary']}")
    print("Database writes performed: False")
    print("Production training approved: False")
    print("==============================================")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
