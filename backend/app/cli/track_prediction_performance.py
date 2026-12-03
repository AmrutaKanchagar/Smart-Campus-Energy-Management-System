"""Generate retrospective actual-versus-predicted performance reports."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.ml.actual_vs_predicted import (
    track_prediction_performance,
    write_tracking_csv,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_EXPERIMENT_JSON = (
    REPOSITORY_ROOT / "reports/experimental_monthly_net_consumption.json"
)
DEFAULT_EVALUATION_CSV = (
    REPOSITORY_ROOT
    / "reports/experimental_monthly_net_consumption_evaluation.csv"
)
DEFAULT_PERFORMANCE_JSON = (
    REPOSITORY_ROOT
    / "reports/experimental_monthly_net_consumption_performance.json"
)
DEFAULT_TRACKING_CSV = (
    REPOSITORY_ROOT
    / "reports/experimental_monthly_net_consumption_performance_tracking.csv"
)
ORIGINAL_EXPERIMENT_JSON = (
    REPOSITORY_ROOT / "reports/experimental_monthly_net_consumption.json"
)
ORIGINAL_EVALUATION_CSV = (
    REPOSITORY_ROOT
    / "reports/experimental_monthly_net_consumption_evaluation.csv"
)


def _validate_output_paths(
    experiment_json: Path,
    evaluation_csv: Path,
    performance_json: Path,
    tracking_csv: Path,
) -> None:
    protected_paths = {
        experiment_json.resolve(),
        evaluation_csv.resolve(),
        ORIGINAL_EXPERIMENT_JSON.resolve(),
        ORIGINAL_EVALUATION_CSV.resolve(),
    }
    outputs = [performance_json.resolve(), tracking_csv.resolve()]
    if outputs[0] == outputs[1]:
        raise ValueError("Performance JSON and tracking CSV output paths must differ")
    if any(path in protected_paths for path in outputs):
        raise ValueError(
            "Output paths must not overwrite input files or the original "
            "experiment report/evaluation CSV"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Track retrospective performance from stored monthly experiment "
            "predictions."
        )
    )
    parser.add_argument(
        "--experiment-json", type=Path, default=DEFAULT_EXPERIMENT_JSON
    )
    parser.add_argument(
        "--evaluation-csv", type=Path, default=DEFAULT_EVALUATION_CSV
    )
    parser.add_argument(
        "--performance-json", type=Path, default=DEFAULT_PERFORMANCE_JSON
    )
    parser.add_argument(
        "--tracking-csv", type=Path, default=DEFAULT_TRACKING_CSV
    )
    args = parser.parse_args(argv)

    try:
        _validate_output_paths(
            args.experiment_json,
            args.evaluation_csv,
            args.performance_json,
            args.tracking_csv,
        )
        report, comparisons = track_prediction_performance(
            args.experiment_json, args.evaluation_csv
        )
        args.performance_json.parent.mkdir(parents=True, exist_ok=True)
        args.performance_json.write_text(
            json.dumps(
                report,
                indent=2,
                ensure_ascii=False,
                sort_keys=True,
                allow_nan=False,
            )
            + "\n",
            encoding="utf-8",
        )
        write_tracking_csv(args.tracking_csv, comparisons)
    except (OSError, ValueError) as exc:
        print(f"Performance tracking failed: {exc}", file=sys.stderr)
        return 2

    exploratory = report["exploratory_performance"]
    official = report["official_verified_performance"]
    print(
        "Performance tracking: "
        f"{report['comparison_month_count']} comparison months "
        f"({len(comparisons)} model/month rows)"
    )
    print(
        "Exploratory: "
        f"{exploratory['status']} "
        f"({exploratory['comparison_month_count']} unverified months)"
    )
    print(
        "Official verified: "
        f"{official['status']} "
        f"({official['verified_comparison_count']} verified months)"
    )
    print(f"Performance JSON: {args.performance_json}")
    print(f"Tracking CSV: {args.tracking_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
