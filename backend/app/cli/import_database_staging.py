"""Preview or explicitly approve a controlled staging import."""

import argparse

from app import create_app
from app.services.dataset_ingestion import read_dataset
from app.services.dataset_validation import validate_dataset
from app.services.database_import import build_database_dry_run


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--input",
        default="../dataset/raw/Electricity_Bills_Jan2025_Oct2026.xlsx",
    )
    parser.add_argument("--sheet", default="Bill Details")
    parser.add_argument(
        "--approve-staging-import",
        action="store_true",
        help="Write the source into staging tables in one transaction.",
    )
    args = parser.parse_args()

    dataset = read_dataset(args.input, sheet_name=args.sheet)
    report = validate_dataset(dataset)
    app = create_app()

    with app.app_context():
        if not args.approve_staging_import:
            preview = build_database_dry_run(report)
            print("PREVIEW ONLY — no database writes performed.")
            print("Source records:", len(report.records))
            print("Energy candidates:", preview["monthly_energy_candidate_count"])
            print("Verified actual records:", report.to_dict()["summary"]["verified_actual_records"])
            print("Production training approved: False")
            print("To explicitly approve staging only, use:")
            print("python -m app.cli.import_database_staging --approve-staging-import")
            return 0

        from app.services.database_import_writer import execute_staging_import

        result = execute_staging_import(report)
        print("STAGING IMPORT RESULT")
        for key, value in result.items():
            print(f"{key}: {value}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
