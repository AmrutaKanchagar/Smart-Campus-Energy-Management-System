"""Generate a read-only energy calculation report from an Excel/CSV source."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.services.dataset_ingestion import DatasetIngestionError, read_dataset
from app.services.dataset_validation import validate_dataset
from app.services.energy_calculations import calculate_energy_report

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_SOURCE = REPOSITORY_ROOT / "dataset/raw/Electricity_Bills_Jan2025_Oct2026.xlsx"
DEFAULT_REPORT = REPOSITORY_ROOT / "reports/phase1_energy_calculations.json"


def _json_default(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "is_finite"):
        return format(value, "f")
    raise TypeError(f"Value of type {type(value).__name__} is not JSON serializable")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Calculate energy and bill results without database writes."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--sheet", default="Bill Details")
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    args = parser.parse_args(argv)

    try:
        dataset = read_dataset(args.input, sheet_name=args.sheet)
        validation_report = validate_dataset(dataset)
        report = calculate_energy_report(validation_report)
        destination = args.report
        destination.parent.mkdir(parents=True, exist_ok=True)
        report["generated_at_utc"] = datetime.now(timezone.utc).isoformat()
        with destination.open("w", encoding="utf-8", newline="\n") as output:
            json.dump(
                report,
                output,
                indent=2,
                ensure_ascii=False,
                default=_json_default,
            )
            output.write("\n")
    except (DatasetIngestionError, OSError) as exc:
        print(f"Energy calculation failed: {exc}", file=sys.stderr)
        return 2

    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))
    print(f"Calculation report: {destination}")
    print("Database writes: none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
