"""Create a deterministic reliability assessment from an experiment report."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from app.ml.prediction_reliability import assess_prediction_reliability

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_INPUT = (
    REPOSITORY_ROOT / "reports/experimental_monthly_net_consumption.json"
)
DEFAULT_OUTPUT = (
    REPOSITORY_ROOT
    / "reports/experimental_monthly_net_consumption_reliability.json"
)


def _load_experiment_report(path: Path) -> dict[str, Any]:
    try:
        contents = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Unable to read experiment report {path}: {exc}") from exc
    try:
        report = json.loads(contents)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"Experiment report {path} is not valid JSON: {exc.msg}"
        ) from exc
    if not isinstance(report, dict):
        raise ValueError(f"Experiment report {path} must contain a JSON object")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Assess evidence and limitations for an experimental forecast."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args(argv)

    if args.input.resolve() == args.output.resolve():
        print(
            "Reliability assessment failed: input and output paths must differ.",
            file=sys.stderr,
        )
        return 2

    try:
        report = _load_experiment_report(args.input)
        assessment = assess_prediction_reliability(report)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(
                assessment,
                indent=2,
                ensure_ascii=False,
                sort_keys=True,
                allow_nan=False,
            )
            + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError) as exc:
        print(f"Reliability assessment failed: {exc}", file=sys.stderr)
        return 2

    print(
        "Reliability assessment: "
        f"{assessment['overall_assessment']['classification']}"
    )
    print(f"Assessment report: {args.output}")
    print("Database writes: none; model training and promotion: none")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
