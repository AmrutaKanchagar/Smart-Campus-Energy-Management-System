"""Operator-controlled production model lifecycle commands."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from app.ml.production_model_lifecycle import (
    DEFAULT_APPROVAL_MANIFEST,
    DEFAULT_ARTIFACT_DIRECTORY,
    DEFAULT_DATASET,
    DEFAULT_REGISTRY,
    ProductionTrainingBlocked,
    approve_candidate,
    check_production_readiness,
    list_registered_models,
    promote_approved_model,
    reject_candidate,
    review_candidate,
    rollback_active_model,
    train_production_candidates,
)


def _print_json(value: Any) -> None:
    print(
        json.dumps(
            value,
            indent=2,
            ensure_ascii=False,
            sort_keys=True,
            allow_nan=False,
        )
    )


def _data_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--approvals", type=Path, default=DEFAULT_APPROVAL_MANIFEST)


def _registry_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Check, train, review, approve, promote, or roll back production candidates."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    readiness = subparsers.add_parser(
        "readiness", help="Check verified data and policy requirements without writing."
    )
    _data_arguments(readiness)

    training = subparsers.add_parser(
        "train-candidate", help="Evaluate and register unpromoted production candidates."
    )
    _data_arguments(training)
    _registry_argument(training)
    training.add_argument(
        "--artifacts", type=Path, default=DEFAULT_ARTIFACT_DIRECTORY
    )

    listing = subparsers.add_parser("list", help="List registered model versions.")
    _registry_argument(listing)

    review = subparsers.add_parser(
        "review", help="Review one candidate's saved chronological evaluation."
    )
    _registry_argument(review)
    review.add_argument("--version", required=True)

    approve = subparsers.add_parser(
        "approve", help="Explicitly approve a candidate without activating it."
    )
    _registry_argument(approve)
    approve.add_argument("--version", required=True)
    approve.add_argument("--approval-id", required=True)
    approve.add_argument("--reason", required=True)
    approve.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)

    promote = subparsers.add_parser(
        "promote", help="Promote an approved model after explicit confirmation."
    )
    _registry_argument(promote)
    promote.add_argument("--version", required=True)
    promote.add_argument("--reason", required=True)
    promote.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    promote.add_argument(
        "--confirm",
        required=True,
        choices=["PROMOTE"],
        help="Must be PROMOTE to activate the approved candidate.",
    )

    rollback = subparsers.add_parser(
        "rollback", help="Restore an approved model version after explicit confirmation."
    )
    _registry_argument(rollback)
    rollback.add_argument("--version", required=True)
    rollback.add_argument("--operator-id", required=True)
    rollback.add_argument("--reason", required=True)
    rollback.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    rollback.add_argument(
        "--confirm",
        required=True,
        choices=["ROLLBACK"],
        help="Must be ROLLBACK to change the active model.",
    )

    reject = subparsers.add_parser(
        "reject", help="Record an operator's rejection of a candidate."
    )
    _registry_argument(reject)
    reject.add_argument("--version", required=True)
    reject.add_argument("--operator-id", required=True)
    reject.add_argument("--reason", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "readiness":
            readiness = check_production_readiness(args.dataset, args.approvals)
            _print_json(readiness)
            return 0
        if args.command == "train-candidate":
            result = train_production_candidates(
                args.dataset,
                args.approvals,
                args.registry,
                args.artifacts,
            )
            _print_json(
                {
                    "status": "candidates_created_not_promoted",
                    "candidate_versions": result["candidate_versions"],
                    "active_model_version": result["registry"][
                        "active_model_version"
                    ],
                    "registry_path": str(args.registry),
                }
            )
            return 0
        if args.command == "list":
            registry = list_registered_models(args.registry)
            _print_json(
                {
                    "active_model_version": registry["active_model_version"],
                    "models": registry["models"],
                }
            )
            return 0
        if args.command == "review":
            _print_json(review_candidate(args.version, args.registry))
            return 0
        if args.command == "approve":
            entry = approve_candidate(
                args.version,
                args.approval_id,
                args.reason,
                args.dataset,
                args.registry,
            )
            _print_json(
                {
                    "status": entry["status"],
                    "model_version": entry["model_version"],
                    "approval_identifier": entry["approval_identifier"],
                    "approval_timestamp_utc": entry["approval_timestamp_utc"],
                }
            )
            return 0
        if args.command == "promote":
            entry = promote_approved_model(
                args.version, args.reason, args.dataset, args.registry
            )
            _print_json(
                {
                    "status": entry["status"],
                    "model_version": entry["model_version"],
                    "promotion_decision": entry["promotion_decision"],
                }
            )
            return 0
        if args.command == "rollback":
            entry = rollback_active_model(
                args.version,
                args.operator_id,
                args.reason,
                args.dataset,
                args.registry,
            )
            _print_json(
                {
                    "status": entry["status"],
                    "model_version": entry["model_version"],
                    "promotion_decision": entry["promotion_decision"],
                }
            )
            return 0
        if args.command == "reject":
            entry = reject_candidate(
                args.version,
                args.operator_id,
                args.reason,
                args.registry,
            )
            _print_json(
                {
                    "status": entry["status"],
                    "model_version": entry["model_version"],
                    "promotion_decision": entry["promotion_decision"],
                }
            )
            return 0
    except ProductionTrainingBlocked as exc:
        print(
            f"Production candidate training blocked: {exc}",
            file=sys.stderr,
        )
        _print_json(exc.readiness)
        return 2
    except (OSError, ValueError) as exc:
        print(f"Production model lifecycle failed: {exc}", file=sys.stderr)
        return 2

    print("Unknown production lifecycle command.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
