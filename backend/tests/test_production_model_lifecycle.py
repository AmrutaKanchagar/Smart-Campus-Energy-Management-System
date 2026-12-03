import csv
import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from app.cli.production_model_lifecycle import main as lifecycle_cli
from app.ml.production_model_lifecycle import (
    DEFAULT_DATASET,
    ProductionObservation,
    ProductionTrainingBlocked,
    _chronological_evaluate,
    _compare_with_active_model,
    _comparison_to_persistence,
    approve_candidate,
    check_production_readiness,
    load_model_registry,
    promote_approved_model,
    reject_candidate,
    rollback_active_model,
    train_production_candidates,
)
from app.services.dataset_ingestion import read_dataset

HEADERS = [
    "Month",
    "Billing From",
    "Billing To (Reading Date)",
    "Import Rdg - Present",
    "Import Rdg - Previous",
    "Export Rdg - Present",
    "Export Rdg - Previous",
    "Meter Constant",
    "Import Units (kWh)",
    "Export Units (kWh)",
    "Net Consumption (kWh)",
    "Total Bill (Rs)",
    "Fixed Charges (Rs)",
    "Energy Charges (Rs)",
    "Tax (Rs)",
    "Arrears (Rs)",
    "Credits & Adj. - IOD (Rs)",
    "Net Payable (Rs)",
    "Notes",
    "Verification Status",
]
FIXED_NOW = datetime(2026, 12, 3, 6, 0, tzinfo=timezone.utc)


def _month_from_index(index: int) -> date:
    year_offset, month_offset = divmod(index, 12)
    return date(2024 + year_offset, month_offset + 1, 1)


def _source_rows(
    month_indexes: list[int],
    actuals: list[int] | None = None,
    statuses: list[str] | None = None,
) -> list[dict[str, str]]:
    actuals = actuals or [1000 + ordinal * 35 for ordinal in range(len(month_indexes))]
    statuses = statuses or ["verified"] * len(month_indexes)
    rows = []
    import_previous = Decimal(0)
    export_previous = Decimal(0)
    for month_index, net_value, status in zip(month_indexes, actuals, statuses):
        start = _month_from_index(month_index)
        end = (
            date(start.year + 1, 1, 1)
            if start.month == 12
            else date(start.year, start.month + 1, 1)
        )
        export_units = Decimal(10)
        import_units = Decimal(net_value) + export_units
        import_present = import_previous + import_units
        export_present = export_previous + export_units
        rows.append(
            {
                "Month": start.strftime("%b %Y"),
                "Billing From": start.isoformat(),
                "Billing To (Reading Date)": end.isoformat(),
                "Import Rdg - Present": str(import_present),
                "Import Rdg - Previous": str(import_previous),
                "Export Rdg - Present": str(export_present),
                "Export Rdg - Previous": str(export_previous),
                "Meter Constant": "1",
                "Import Units (kWh)": str(import_units),
                "Export Units (kWh)": str(export_units),
                "Net Consumption (kWh)": str(net_value),
                "Total Bill (Rs)": "31",
                "Fixed Charges (Rs)": "10",
                "Energy Charges (Rs)": "20",
                "Tax (Rs)": "1",
                "Arrears (Rs)": "0",
                "Credits & Adj. - IOD (Rs)": "0",
                "Net Payable (Rs)": "31",
                "Notes": "",
                "Verification Status": status,
            }
        )
        import_previous = import_present
        export_previous = export_present
    return rows


def _write_dataset(
    directory: Path,
    month_indexes: list[int] | None = None,
    actuals: list[int] | None = None,
    statuses: list[str] | None = None,
    *,
    name: str = "source.csv",
) -> Path:
    if month_indexes is None:
        month_indexes = list(range(18))
    rows = _source_rows(month_indexes, actuals, statuses)
    path = directory / name
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=HEADERS)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _write_approvals(
    dataset_path: Path,
    path: Path,
    decisions: list[str] | None = None,
) -> Path:
    records = read_dataset(dataset_path).records
    decisions = decisions or ["approved"] * len(records)
    approvals = []
    for index, record in enumerate(records):
        approvals.append(
            {
                "record_source_reference": record.source_reference,
                "decision": decisions[index],
                "approver_id": f"operator-{index + 1}",
                "approved_at": "2026-12-01T12:00:00Z",
                "approval_source_reference": f"ticket:ENERGY-{index + 1}",
            }
        )
    path.write_text(
        json.dumps(
            {
                "source_dataset_sha256": hashlib.sha256(
                    dataset_path.read_bytes()
                ).hexdigest(),
                "approvals": approvals,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def _training_paths(directory: Path) -> tuple[Path, Path, Path]:
    registry = directory / "trained_models" / "registry.json"
    artifacts = directory / "trained_models" / "artifacts"
    approvals = directory / "approvals.json"
    return registry, artifacts, approvals


def _train_fixture(
    directory: Path,
    *,
    month_indexes: list[int] | None = None,
    actuals: list[int] | None = None,
) -> tuple[Path, Path, Path, Path, dict]:
    source = _write_dataset(directory, month_indexes, actuals)
    registry, artifacts, approvals = _training_paths(directory)
    _write_approvals(source, approvals)
    result = train_production_candidates(
        source,
        approvals,
        registry,
        artifacts,
        now=FIXED_NOW,
    )
    return source, registry, artifacts, approvals, result


def _train_old_active_then_fresh_candidates(
    directory: Path,
) -> tuple[Path, Path, str, str, dict]:
    directory.mkdir(parents=True, exist_ok=True)
    registry, artifacts, _ = _training_paths(directory)
    old_dataset = _write_dataset(directory, name="source-v1.csv")
    old_approvals = _write_approvals(old_dataset, directory / "approvals-v1.json")
    old_result = train_production_candidates(
        old_dataset, old_approvals, registry, artifacts, now=FIXED_NOW
    )
    old_persistence_version = next(
        entry["model_version"]
        for entry in old_result["registry"]["models"]
        if entry["model_name"] == "persistence_baseline"
    )
    approve_candidate(
        old_persistence_version,
        "operator-old-dataset",
        "approve historical persistence model",
        old_dataset,
        registry,
        now=FIXED_NOW,
    )
    promote_approved_model(
        old_persistence_version,
        "activate historical persistence model",
        old_dataset,
        registry,
        now=FIXED_NOW,
    )

    new_dataset = _write_dataset(
        directory,
        actuals=[2000 + 20 * index for index in range(18)],
        name="source-v2.csv",
    )
    new_approvals = _write_approvals(new_dataset, directory / "approvals-v2.json")
    new_result = train_production_candidates(
        new_dataset, new_approvals, registry, artifacts, now=FIXED_NOW
    )
    regression_version = next(
        entry["model_version"]
        for entry in new_result["registry"]["models"]
        if entry["model_name"] == "calendar_month_linear_regression"
        and entry["model_version"] in new_result["candidate_versions"]
    )
    return new_dataset, registry, old_persistence_version, regression_version, new_result


class ProductionModelLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _activate_initial_and_replacement(self) -> tuple[Path, Path, str, str]:
        source, registry, _, _, result = _train_fixture(self.directory)
        persistence_version = next(
            entry["model_version"]
            for entry in result["registry"]["models"]
            if entry["model_name"] == "persistence_baseline"
        )
        regression_version = next(
            entry["model_version"]
            for entry in result["registry"]["models"]
            if entry["model_name"] == "calendar_month_linear_regression"
        )
        approve_candidate(
            persistence_version,
            "operator-approval-initial",
            "approve initial persistence baseline",
            source,
            registry,
            now=FIXED_NOW,
        )
        promote_approved_model(
            persistence_version,
            "activate initial persistence baseline",
            source,
            registry,
            now=FIXED_NOW,
        )
        approve_candidate(
            regression_version,
            "operator-approval-replacement",
            "approve regression candidate",
            source,
            registry,
            now=FIXED_NOW,
        )
        promote_approved_model(
            regression_version,
            "replace persistence with improved regression",
            source,
            registry,
            now=FIXED_NOW,
        )
        promoted_registry = load_model_registry(registry)
        promoted_regression = next(
            entry
            for entry in promoted_registry["models"]
            if entry["model_version"] == regression_version
        )
        self.assertTrue(
            promoted_regression["promotion_decision"]["active_model_comparison"][
                "strictly_improves_both"
            ]
        )
        return source, registry, persistence_version, regression_version

    def test_real_workbook_is_blocked_without_verified_approved_records(self) -> None:
        source_report = (
            Path(__file__).resolve().parents[2]
            / "reports/experimental_monthly_net_consumption.json"
        )
        evaluation_csv = source_report.with_name(
            "experimental_monthly_net_consumption_evaluation.csv"
        )
        workbook_before = DEFAULT_DATASET.read_bytes()
        experiment_before = source_report.read_bytes()
        evaluation_before = evaluation_csv.read_bytes()
        registry, artifacts, _ = _training_paths(self.directory)

        readiness = check_production_readiness(
            DEFAULT_DATASET,
            self.directory / "no_approvals.json",
        )
        self.assertEqual(readiness["verified_actual_record_count"], 0)
        self.assertEqual(readiness["approved_verified_observation_count"], 0)
        self.assertFalse(readiness["can_train_candidates"])
        with self.assertRaises(ProductionTrainingBlocked):
            train_production_candidates(
                DEFAULT_DATASET,
                self.directory / "no_approvals.json",
                registry,
                artifacts,
                now=FIXED_NOW,
            )
        self.assertFalse(registry.exists())
        self.assertFalse(artifacts.exists())
        self.assertEqual(DEFAULT_DATASET.read_bytes(), workbook_before)
        self.assertEqual(source_report.read_bytes(), experiment_before)
        self.assertEqual(evaluation_csv.read_bytes(), evaluation_before)

    def test_correctly_bound_approval_manifest_is_accepted(self) -> None:
        dataset = _write_dataset(self.directory)
        approvals = _write_approvals(dataset, self.directory / "approvals.json")

        readiness = check_production_readiness(dataset, approvals)

        self.assertTrue(readiness["approval_manifest_present"])
        self.assertTrue(readiness["can_train_candidates"])

    def test_missing_and_malformed_approval_dataset_hashes_block_readiness(self) -> None:
        dataset = _write_dataset(self.directory)
        approvals = _write_approvals(dataset, self.directory / "approvals.json")
        bound_manifest = json.loads(approvals.read_text(encoding="utf-8"))

        for manifest_hash, expected_reason in (
            (None, "missing source_dataset_sha256"),
            ("not-a-sha256", "is malformed"),
        ):
            with self.subTest(manifest_hash=manifest_hash):
                manifest = json.loads(json.dumps(bound_manifest))
                if manifest_hash is None:
                    manifest.pop("source_dataset_sha256")
                else:
                    manifest["source_dataset_sha256"] = manifest_hash
                approvals.write_text(json.dumps(manifest), encoding="utf-8")

                readiness = check_production_readiness(dataset, approvals)

                self.assertFalse(readiness["can_train_candidates"])
                self.assertTrue(
                    any(expected_reason in item for item in readiness["missing_requirements"])
                )

    def test_stale_approval_manifest_fails_closed_when_dataset_changes(self) -> None:
        dataset = _write_dataset(self.directory)
        approvals = _write_approvals(dataset, self.directory / "approvals.json")
        references_before = [
            record.source_reference for record in read_dataset(dataset).records
        ]
        dataset.write_bytes(dataset.read_bytes() + b"\n")
        references_after = [
            record.source_reference for record in read_dataset(dataset).records
        ]

        readiness = check_production_readiness(dataset, approvals)

        self.assertEqual(references_before, references_after)
        self.assertFalse(readiness["can_train_candidates"])
        self.assertTrue(
            any(
                "does not match the current dataset SHA-256" in item
                for item in readiness["missing_requirements"]
            )
        )

    def test_training_with_stale_approval_manifest_creates_no_outputs(self) -> None:
        dataset = _write_dataset(self.directory)
        approvals = _write_approvals(dataset, self.directory / "approvals.json")
        dataset.write_bytes(dataset.read_bytes() + b"\n")
        registry, artifacts, _ = _training_paths(self.directory)

        with self.assertRaises(ProductionTrainingBlocked):
            train_production_candidates(
                dataset, approvals, registry, artifacts, now=FIXED_NOW
            )

        self.assertFalse(registry.exists())
        self.assertFalse(artifacts.exists())

    def test_unverified_records_are_excluded_even_if_exploratory_eligible(self) -> None:
        dataset = _write_dataset(
            self.directory,
            list(range(18)),
            statuses=["unverified"] * 18,
        )
        approvals = _write_approvals(
            dataset, self.directory / "approvals.json"
        )
        readiness = check_production_readiness(dataset, approvals)
        self.assertEqual(readiness["verified_actual_record_count"], 0)
        self.assertEqual(readiness["approved_verified_observation_count"], 0)
        self.assertTrue(
            all(
                item["evidence_status"] == "unverified_actual"
                for item in readiness["excluded_records"]
            )
        )

    def test_estimated_missing_and_rejected_records_are_excluded(self) -> None:
        for source_status in ("estimated", "missing", "rejected"):
            with self.subTest(source_status=source_status):
                directory = self.directory / source_status
                directory.mkdir()
                dataset = _write_dataset(
                    directory,
                    [0],
                    statuses=[source_status],
                )
                approvals = _write_approvals(
                    dataset, directory / "approvals.json"
                )
                readiness = check_production_readiness(dataset, approvals)
                self.assertEqual(
                    readiness["approved_verified_observation_count"], 0
                )
                self.assertEqual(
                    readiness["excluded_records"][0]["evidence_status"],
                    source_status,
                )

    def test_verified_but_unapproved_records_are_excluded(self) -> None:
        dataset = _write_dataset(self.directory, list(range(18)))
        approvals = _write_approvals(
            dataset,
            self.directory / "approvals.json",
            decisions=["rejected"] * 18,
        )
        readiness = check_production_readiness(dataset, approvals)
        self.assertEqual(readiness["verified_actual_record_count"], 18)
        self.assertEqual(readiness["approved_verified_observation_count"], 0)
        self.assertIn(
            "production_approval_rejected",
            readiness["excluded_records"][0]["reasons"],
        )

    def test_invalid_period_duplicate_overlap_and_continuity_records_are_excluded(self) -> None:
        rows = _source_rows([0, 1])
        rows[0]["Billing To (Reading Date)"] = "2024-02-02"
        path = self.directory / "invalid-period.csv"
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=HEADERS)
            writer.writeheader()
            writer.writerows(rows[:1])
        approvals = _write_approvals(path, self.directory / "invalid-approvals.json")
        readiness = check_production_readiness(path, approvals)
        self.assertEqual(readiness["approved_verified_observation_count"], 0)
        self.assertIn(
            "billing_period_is_not_one_complete_calendar_month",
            readiness["excluded_records"][0]["reasons"],
        )

        duplicate_path = self.directory / "duplicate.csv"
        duplicate_rows = _source_rows([0, 0])
        with duplicate_path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=HEADERS)
            writer.writeheader()
            writer.writerows(duplicate_rows)
        duplicate_approvals = _write_approvals(
            duplicate_path, self.directory / "duplicate-approvals.json"
        )
        duplicate_readiness = check_production_readiness(
            duplicate_path, duplicate_approvals
        )
        self.assertEqual(
            duplicate_readiness["approved_verified_observation_count"], 0
        )
        self.assertTrue(
            any(
                "duplicate_billing_period" in row["reasons"]
                for row in duplicate_readiness["excluded_records"]
            )
        )

        overlap_path = self.directory / "overlap.csv"
        overlap_rows = _source_rows([0, 1])
        overlap_rows[1]["Billing From"] = "2024-01-15"
        overlap_rows[1]["Billing To (Reading Date)"] = "2024-02-15"
        with overlap_path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=HEADERS)
            writer.writeheader()
            writer.writerows(overlap_rows)
        overlap_approvals = _write_approvals(
            overlap_path, self.directory / "overlap-approvals.json"
        )
        overlap_readiness = check_production_readiness(
            overlap_path, overlap_approvals
        )
        self.assertEqual(
            overlap_readiness["approved_verified_observation_count"], 0
        )
        self.assertTrue(
            any(
                any("overlapping_billing_periods" in reason for reason in row["reasons"])
                for row in overlap_readiness["excluded_records"]
            )
        )

        continuity_path = self.directory / "continuity.csv"
        continuity_rows = _source_rows([0, 1])
        continuity_rows[1]["Import Rdg - Previous"] = "999999"
        with continuity_path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=HEADERS)
            writer.writeheader()
            writer.writerows(continuity_rows)
        continuity_approvals = _write_approvals(
            continuity_path, self.directory / "continuity-approvals.json"
        )
        continuity_readiness = check_production_readiness(
            continuity_path, continuity_approvals
        )
        self.assertEqual(
            continuity_readiness["approved_verified_observation_count"], 1
        )
        self.assertEqual(continuity_readiness["excluded_record_count"], 1)
        self.assertTrue(
            any(
                any(
                    "meter_reading_continuity_mismatch" in reason
                    for reason in row["reasons"]
                )
                for row in continuity_readiness["excluded_records"]
            )
        )

    def test_consumption_reconciliation_errors_are_excluded(self) -> None:
        rows = _source_rows([0])
        rows[0]["Net Consumption (kWh)"] = "9999"
        dataset = self.directory / "mismatch.csv"
        with dataset.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=HEADERS)
            writer.writeheader()
            writer.writerows(rows)
        approvals = _write_approvals(dataset, self.directory / "approvals.json")
        readiness = check_production_readiness(dataset, approvals)
        self.assertEqual(readiness["approved_verified_observation_count"], 0)
        self.assertTrue(
            any(
                "net_consumption_does_not_reconcile" in reason
                or "validation_finding:net_consumption_mismatch" in reason
                for reason in readiness["excluded_records"][0]["reasons"]
            )
        )

    def test_insufficient_training_observations_block_candidate_creation(self) -> None:
        dataset = _write_dataset(self.directory, list(range(10)))
        approvals = _write_approvals(dataset, self.directory / "approvals.json")
        registry, artifacts, _ = _training_paths(self.directory)
        readiness = check_production_readiness(dataset, approvals)
        self.assertFalse(readiness["can_train_candidates"])
        self.assertIn(
            "At least 12 approved verified observations",
            " ".join(readiness["missing_requirements"]),
        )
        with self.assertRaises(ProductionTrainingBlocked):
            train_production_candidates(
                dataset, approvals, registry, artifacts, now=FIXED_NOW
            )
        self.assertFalse(registry.exists())
        self.assertFalse(artifacts.exists())

    def test_insufficient_holdout_observations_block_candidate_creation(self) -> None:
        dataset = _write_dataset(self.directory, list(range(17)))
        approvals = _write_approvals(dataset, self.directory / "approvals.json")
        readiness = check_production_readiness(dataset, approvals)
        self.assertEqual(readiness["chronological_holdout_prediction_count"], 5)
        self.assertIn(
            "At least 6 chronological holdout predictions",
            " ".join(readiness["missing_requirements"]),
        )

    def test_chronological_evaluation_preserves_gaps_without_imputation(self) -> None:
        indexes = [index for index in range(19) if index != 14]
        dataset = _write_dataset(self.directory, indexes)
        approvals = _write_approvals(dataset, self.directory / "approvals.json")
        readiness = check_production_readiness(dataset, approvals)
        self.assertTrue(readiness["can_train_candidates"])
        gap_directory = self.directory / "gap-run"
        gap_directory.mkdir()
        _, registry, _, _, result = _train_fixture(
            gap_directory, month_indexes=indexes
        )
        self.assertTrue(registry.exists())
        model = next(
            item
            for item in result["registry"]["models"]
            if item["model_name"] == "persistence_baseline"
        )
        months = [item["month"] for item in model["evaluation_predictions"]]
        self.assertEqual(months, ["2025-01", "2025-02", "2025-04", "2025-05", "2025-06", "2025-07"])
        april = model["evaluation_predictions"][2]
        self.assertEqual(april["months_since_previous_observation"], 2)
        self.assertEqual(len(months), 6)

    def test_walk_forward_predictions_use_only_prior_observations(self) -> None:
        observations = [
            ProductionObservation(
                period_start=_month_from_index(index),
                net_consumption_kwh=Decimal(1000 + index * 10),
                source_reference=f"source:{index}",
            )
            for index in range(15)
        ]
        original = _chronological_evaluate(observations)
        changed_future = list(observations)
        changed_future[13] = ProductionObservation(
            period_start=changed_future[13].period_start,
            net_consumption_kwh=Decimal("999999"),
            source_reference=changed_future[13].source_reference,
        )
        changed = _chronological_evaluate(changed_future)
        first_predictions = original[0]["predictions"]
        changed_predictions = changed[0]["predictions"]
        self.assertEqual(first_predictions, changed_predictions)
        self.assertEqual(original[0]["training_observation_count"], 12)
        self.assertEqual(original[0]["last_training_month"], "2024-12")
        self.assertEqual(
            original[0]["months_since_previous_observation"], 1
        )

    def test_negative_regression_predictions_are_zero_guarded_and_reported(self) -> None:
        values = [max(10, 1300 - 100 * index) for index in range(18)]
        dataset = _write_dataset(
            self.directory,
            list(range(18)),
            values,
        )
        approvals = _write_approvals(dataset, self.directory / "approvals.json")
        registry, artifacts, _ = _training_paths(self.directory)
        result = train_production_candidates(
            dataset, approvals, registry, artifacts, now=FIXED_NOW
        )
        regression = next(
            item
            for item in result["registry"]["models"]
            if item["model_name"] == "calendar_month_linear_regression"
        )
        self.assertGreater(
            regression["metrics"]["nonnegative_safeguard_applied_count"], 0
        )
        safeguarded = [
            row
            for row in regression["evaluation_predictions"]
            if row["nonnegative_safeguard_applied"]
        ]
        self.assertTrue(safeguarded)
        self.assertTrue(all(row["predicted_kwh"] == 0 for row in safeguarded))
        self.assertTrue(all(row["raw_predicted_kwh"] < 0 for row in safeguarded))

    def test_alternative_requires_strict_improvement_in_both_metrics(self) -> None:
        baseline = {"mae_kwh": 10.0, "rmse_kwh": 15.0}
        only_mae = _comparison_to_persistence(
            "three_observation_moving_average",
            {"mae_kwh": 9.0, "rmse_kwh": 16.0},
            baseline,
        )
        only_rmse = _comparison_to_persistence(
            "calendar_month_linear_regression",
            {"mae_kwh": 11.0, "rmse_kwh": 14.0},
            baseline,
        )
        both = _comparison_to_persistence(
            "calendar_month_linear_regression",
            {"mae_kwh": 9.0, "rmse_kwh": 14.0},
            baseline,
        )
        self.assertFalse(only_mae["acceptable_candidate"])
        self.assertFalse(only_rmse["acceptable_candidate"])
        self.assertTrue(both["acceptable_candidate"])

    def test_active_model_replacement_requires_strict_improvement_in_both_metrics(
        self,
    ) -> None:
        active = {
            "model_version": "persistence_baseline-v0001",
            "model_name": "persistence_baseline",
            "source_dataset_sha256": "a" * 64,
            "training_dataset_source_references": ["train:1"],
            "training_configuration": {"code_version": "lifecycle-v1"},
            "evaluation_predictions": [
                {
                    "month": "2025-01",
                    "source_reference": "holdout:1",
                    "actual_kwh": 100.0,
                }
            ],
            "metrics": {"mae_kwh": 10.0, "rmse_kwh": 15.0},
        }
        cases = (
            (9.0, 14.0, True),
            (9.0, 16.0, False),
            (11.0, 14.0, False),
            (10.0, 15.0, False),
        )
        for mae, rmse, expected in cases:
            with self.subTest(mae=mae, rmse=rmse):
                candidate = {
                    **active,
                    "model_version": "calendar_month_linear_regression-v0001",
                    "model_name": "calendar_month_linear_regression",
                    "metrics": {"mae_kwh": mae, "rmse_kwh": rmse},
                }
                comparison = _compare_with_active_model(
                    {"models": [active]}, candidate, active
                )
                self.assertEqual(comparison["strictly_improves_both"], expected)

    def test_active_model_comparison_rejects_a_different_holdout(self) -> None:
        active = {
            "model_version": "persistence_baseline-v0001",
            "model_name": "persistence_baseline",
            "source_dataset_sha256": "a" * 64,
            "training_dataset_source_references": ["train:1"],
            "training_configuration": {"code_version": "lifecycle-v1"},
            "evaluation_predictions": [
                {
                    "month": "2025-01",
                    "source_reference": "holdout:1",
                    "actual_kwh": 100.0,
                }
            ],
            "metrics": {"mae_kwh": 10.0, "rmse_kwh": 15.0},
        }
        candidate = {
            **active,
            "model_version": "calendar_month_linear_regression-v0001",
            "model_name": "calendar_month_linear_regression",
            "evaluation_predictions": [
                {
                    "month": "2025-02",
                    "source_reference": "holdout:2",
                    "actual_kwh": 100.0,
                }
            ],
            "metrics": {"mae_kwh": 1.0, "rmse_kwh": 1.0},
        }
        with self.assertRaisesRegex(ValueError, "same chronological holdout"):
            _compare_with_active_model({"models": [active]}, candidate, active)

    def test_active_comparison_uses_fresh_run_not_historical_evaluation(self) -> None:
        (
            new_dataset,
            registry_path,
            old_active_version,
            replacement_version,
            fresh_result,
        ) = _train_old_active_then_fresh_candidates(self.directory)
        registry = load_model_registry(registry_path)
        active = next(
            item
            for item in registry["models"]
            if item["model_version"] == old_active_version
        )
        replacement = next(
            item
            for item in registry["models"]
            if item["model_version"] == replacement_version
        )
        fresh_persistence = next(
            item
            for item in fresh_result["registry"]["models"]
            if item["model_name"] == "persistence_baseline"
            and item["model_version"] in fresh_result["candidate_versions"]
        )
        self.assertNotEqual(
            active["source_dataset_sha256"], replacement["source_dataset_sha256"]
        )
        self.assertNotEqual(
            active["training_dataset_source_references"],
            replacement["training_dataset_source_references"],
        )
        self.assertNotEqual(active["metrics"], fresh_persistence["metrics"])

        comparison = _compare_with_active_model(registry, replacement, active)

        self.assertEqual(comparison["active_model_version"], old_active_version)
        self.assertEqual(
            comparison["active_algorithm_evaluation_model_version"],
            fresh_persistence["model_version"],
        )
        self.assertEqual(
            comparison["active_model_metrics"], fresh_persistence["metrics"]
        )
        self.assertEqual(
            comparison["holdout_months"],
            [row["month"] for row in fresh_persistence["evaluation_predictions"]],
        )
        self.assertGreater(comparison["mae_improvement_over_active_kwh"], 0)
        self.assertGreater(comparison["rmse_improvement_over_active_kwh"], 0)

        approve_candidate(
            replacement_version,
            "operator-fresh-run",
            "approve replacement on new dataset",
            new_dataset,
            registry_path,
            now=FIXED_NOW,
        )
        promoted = promote_approved_model(
            replacement_version,
            "promote replacement with fresh comparison",
            new_dataset,
            registry_path,
            now=FIXED_NOW,
        )
        self.assertEqual(promoted["status"], "active")
        self.assertEqual(
            promoted["promotion_decision"]["active_model_comparison"][
                "active_algorithm_evaluation_model_version"
            ],
            fresh_persistence["model_version"],
        )

    def test_missing_or_mismatched_fresh_evaluation_blocks_promotion(self) -> None:
        mismatch_fields = (
            "missing",
            "source_dataset_sha256",
            "training_dataset_source_references",
            "training_configuration",
            "holdout_signature",
        )
        for mismatch in mismatch_fields:
            with self.subTest(mismatch=mismatch):
                directory = self.directory / mismatch
                directory.mkdir()
                (
                    new_dataset,
                    registry_path,
                    old_active_version,
                    replacement_version,
                    fresh_result,
                ) = _train_old_active_then_fresh_candidates(directory)
                approve_candidate(
                    replacement_version,
                    "operator-fresh-run",
                    "approve replacement before evidence mutation",
                    new_dataset,
                    registry_path,
                    now=FIXED_NOW,
                )
                registry = load_model_registry(registry_path)
                fresh_persistence = next(
                    item
                    for item in fresh_result["registry"]["models"]
                    if item["model_name"] == "persistence_baseline"
                    and item["model_version"] in fresh_result["candidate_versions"]
                )
                persisted_fresh = next(
                    item
                    for item in registry["models"]
                    if item["model_version"] == fresh_persistence["model_version"]
                )
                if mismatch == "missing":
                    registry["models"].remove(persisted_fresh)
                elif mismatch == "source_dataset_sha256":
                    persisted_fresh["source_dataset_sha256"] = "f" * 64
                elif mismatch == "training_dataset_source_references":
                    persisted_fresh["training_dataset_source_references"][0] = (
                        "different-training-reference"
                    )
                elif mismatch == "training_configuration":
                    persisted_fresh["training_configuration"]["code_version"] = (
                        "different-code-version"
                    )
                else:
                    persisted_fresh["evaluation_predictions"][0][
                        "source_reference"
                    ] = "different-holdout-reference"
                registry_path.write_text(json.dumps(registry), encoding="utf-8")

                with self.assertRaisesRegex(
                    ValueError, "same chronological holdout observations"
                ):
                    promote_approved_model(
                        replacement_version,
                        "attempt replacement without matching evaluation evidence",
                        new_dataset,
                        registry_path,
                        now=FIXED_NOW,
                    )

                self.assertEqual(
                    load_model_registry(registry_path)["active_model_version"],
                    old_active_version,
                )

    def test_training_creates_candidates_but_does_not_promote(self) -> None:
        _, registry_path, _, _, result = _train_fixture(self.directory)
        registry = load_model_registry(registry_path)
        self.assertEqual(registry["active_model_version"], None)
        self.assertEqual(
            {item["status"] for item in registry["models"]},
            {"candidate"},
        )
        self.assertEqual(len(result["candidate_versions"]), 3)
        self.assertEqual(
            {item["model_name"] for item in registry["models"]},
            {
                "persistence_baseline",
                "three_observation_moving_average",
                "calendar_month_linear_regression",
            },
        )

    def test_registry_records_required_metadata_and_hashes(self) -> None:
        source, registry_path, _, _, result = _train_fixture(self.directory)
        entry = result["registry"]["models"][0]
        required_fields = {
            "model_version",
            "model_name",
            "algorithm",
            "status",
            "created_at_utc",
            "training_dataset_source_references",
            "source_dataset_sha256",
            "training_observation_count",
            "training_period_start",
            "training_period_end",
            "evaluation_observation_count",
            "metrics",
            "persistence_baseline_comparison",
            "model_artifact_path",
            "model_artifact_sha256",
            "training_configuration",
            "promotion_decision",
            "approval_identifier",
            "approval_timestamp_utc",
        }
        self.assertTrue(required_fields.issubset(entry))
        self.assertEqual(
            entry["source_dataset_sha256"],
            hashlib.sha256(source.read_bytes()).hexdigest(),
        )
        artifact = registry_path.parent / entry["model_artifact_path"]
        self.assertEqual(
            entry["model_artifact_sha256"],
            hashlib.sha256(artifact.read_bytes()).hexdigest(),
        )
        self.assertEqual(entry["evaluation_observation_count"], 6)
        self.assertEqual(
            entry["metrics"]["zero_actuals_excluded_from_mape"],
            0,
        )

    def test_initial_persistence_baseline_requires_explicit_approval_and_can_activate(
        self,
    ) -> None:
        source, registry, _, _, result = _train_fixture(self.directory)
        version = next(
            entry["model_version"]
            for entry in result["registry"]["models"]
            if entry["model_name"] == "persistence_baseline"
        )
        with self.assertRaisesRegex(ValueError, "Only approved models"):
            promote_approved_model(
                version,
                "activate",
                source,
                registry,
                now=FIXED_NOW,
            )
        approved = approve_candidate(
            version,
            "operator-approval-1",
            "Reviewed chronological results.",
            source,
            registry,
            now=FIXED_NOW,
        )
        self.assertEqual(approved["status"], "approved")
        self.assertEqual(approved["approval_identifier"], "operator-approval-1")
        self.assertIsNone(load_model_registry(registry)["active_model_version"])
        promoted = promote_approved_model(
            version, "activate initial persistence baseline", source, registry, now=FIXED_NOW
        )
        self.assertEqual(promoted["status"], "active")
        self.assertEqual(
            load_model_registry(registry)["active_model_version"], version
        )

    def test_invalid_status_transitions_are_rejected(self) -> None:
        source, registry_path, _, _, result = _train_fixture(self.directory)
        version = result["candidate_versions"][0]
        reject_candidate(
            version,
            "operator-1",
            "Rejected after review.",
            registry_path,
            now=FIXED_NOW,
        )
        with self.assertRaisesRegex(ValueError, "Only candidate models"):
            approve_candidate(
                version,
                "operator-approval-1",
                "try to approve",
                source,
                registry_path,
                now=FIXED_NOW,
            )
        self.assertIsNone(load_model_registry(registry_path)["active_model_version"])

    def test_equal_performance_candidate_cannot_replace_active_model(self) -> None:
        source, registry_path, _, _, first_result = _train_fixture(self.directory)
        first_version = next(
            item["model_version"]
            for item in first_result["registry"]["models"]
            if item["model_name"] == "persistence_baseline"
        )
        approve_candidate(
            first_version,
            "operator-approval-1",
            "approve initial baseline",
            source,
            registry_path,
            now=FIXED_NOW,
        )
        promote_approved_model(
            first_version,
            "activate initial baseline",
            source,
            registry_path,
            now=FIXED_NOW,
        )
        second_result = train_production_candidates(
            source,
            self.directory / "approvals.json",
            registry_path,
            self.directory / "trained_models" / "artifacts",
            now=FIXED_NOW,
        )
        equal_version = next(
            version
            for version in second_result["candidate_versions"]
            if version.startswith("persistence_baseline-v")
            and version != first_version
        )
        approve_candidate(
            equal_version,
            "operator-approval-2",
            "approve same-performing baseline candidate",
            source,
            registry_path,
            now=FIXED_NOW,
        )

        with self.assertRaisesRegex(ValueError, "strictly lower MAE and RMSE"):
            promote_approved_model(
                equal_version,
                "attempt equal replacement",
                source,
                registry_path,
                now=FIXED_NOW,
            )

        registry = load_model_registry(registry_path)
        self.assertEqual(registry["active_model_version"], first_version)
        blocked_event = next(
            event
            for event in registry["lifecycle_events"]
            if event["event"] == "promotion_blocked"
        )
        self.assertFalse(
            blocked_event["active_model_comparison"]["strictly_improves_both"]
        )

    def test_artifact_and_source_hashes_are_verified_before_promotion(self) -> None:
        source, registry, _, _, result = _train_fixture(self.directory)
        version = next(
            entry["model_version"]
            for entry in result["registry"]["models"]
            if entry["model_name"] == "persistence_baseline"
        )
        approved = approve_candidate(
            version,
            "operator-approval-2",
            "reviewed",
            source,
            registry,
            now=FIXED_NOW,
        )
        artifact = registry.parent / approved["model_artifact_path"]
        artifact.write_text("corrupted", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "artifact SHA-256 mismatch"):
            promote_approved_model(
                version, "activate", source, registry, now=FIXED_NOW
            )
        self.assertIsNone(load_model_registry(registry)["active_model_version"])

    def test_source_hash_is_verified_before_approval(self) -> None:
        source, registry, _, _, result = _train_fixture(self.directory)
        version = result["candidate_versions"][0]
        source.write_bytes(source.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "Source dataset SHA-256 mismatch"):
            approve_candidate(
                version,
                "operator-approval-3",
                "reviewed",
                source,
                registry,
                now=FIXED_NOW,
            )
        self.assertEqual(
            load_model_registry(registry)["models"][0]["status"],
            "candidate",
        )

    def test_rollback_restores_previous_active_and_preserves_both_versions(self) -> None:
        source, registry_path, first_version, second_version = (
            self._activate_initial_and_replacement()
        )
        historical_registry = load_model_registry(registry_path)
        historical_entry = next(
            entry
            for entry in historical_registry["models"]
            if entry["model_version"] == first_version
        )
        historical_source_hash = historical_entry["source_dataset_sha256"]
        historical_references = historical_entry[
            "training_dataset_source_references"
        ]
        source.write_bytes(source.read_bytes() + b"\n")
        rolled_back = rollback_active_model(
            first_version,
            "operator-rollback-1",
            "restore prior tested baseline",
            source,
            registry_path,
            now=FIXED_NOW,
        )
        registry = load_model_registry(registry_path)
        statuses = {
            item["model_version"]: item["status"] for item in registry["models"]
        }
        self.assertEqual(rolled_back["status"], "active")
        self.assertEqual(registry["active_model_version"], first_version)
        self.assertEqual(statuses[first_version], "active")
        self.assertEqual(statuses[second_version], "approved")
        rollback_event = next(
            event for event in registry["lifecycle_events"]
            if event["event"] == "model_rollback"
        )
        self.assertEqual(
            rollback_event["previous_active_model_version"], second_version
        )
        self.assertEqual(
            rollback_event["source_dataset_sha256"], historical_source_hash
        )
        self.assertEqual(
            rollback_event["training_dataset_source_references"],
            historical_references,
        )
        restored_entry = next(
            entry
            for entry in registry["models"]
            if entry["model_version"] == first_version
        )
        self.assertEqual(restored_entry["source_dataset_sha256"], historical_source_hash)
        self.assertEqual(
            restored_entry["training_dataset_source_references"],
            historical_references,
        )

    def test_corrupted_historical_artifact_prevents_rollback(self) -> None:
        _, registry_path, old_version, active_version = (
            self._activate_initial_and_replacement()
        )
        registry = load_model_registry(registry_path)
        old_entry = next(
            entry for entry in registry["models"] if entry["model_version"] == old_version
        )
        artifact = registry_path.parent / old_entry["model_artifact_path"]
        artifact.write_bytes(artifact.read_bytes() + b"corruption")

        with self.assertRaisesRegex(ValueError, "artifact SHA-256 mismatch"):
            rollback_active_model(
                old_version,
                "operator-rollback-corrupt",
                "attempt corrupted historical restore",
                self.directory / "source-now-different.csv",
                registry_path,
                now=FIXED_NOW,
            )

        self.assertEqual(
            load_model_registry(registry_path)["active_model_version"],
            active_version,
        )

    def test_registry_rejects_duplicate_versions_and_inconsistent_active_state(self) -> None:
        _, registry_path, _, _, result = _train_fixture(self.directory)
        registry = json.loads(json.dumps(result["registry"]))
        registry["models"].append(dict(registry["models"][0]))
        registry_path.write_text(json.dumps(registry), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate model version"):
            load_model_registry(registry_path)
        registry = json.loads(json.dumps(result["registry"]))
        registry["active_model_version"] = "persistence_baseline-v9999"
        registry_path.write_text(json.dumps(registry), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not identify an active"):
            load_model_registry(registry_path)
        registry = json.loads(json.dumps(result["registry"]))
        registry["models"][0]["status"] = []
        registry_path.write_text(json.dumps(registry), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "status is invalid"):
            load_model_registry(registry_path)

    def test_cli_default_dataset_is_repository_relative_and_readiness_is_safe(self) -> None:
        self.assertEqual(
            DEFAULT_DATASET,
            Path(__file__).resolve().parents[2]
            / "dataset/raw/Electricity_Bills_Jan2025_Oct2026.xlsx",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            output = io.StringIO()
            with redirect_stdout(output):
                result = lifecycle_cli(
                    [
                        "readiness",
                        "--dataset",
                        str(DEFAULT_DATASET),
                        "--approvals",
                        str(Path(temp_dir) / "missing.json"),
                    ]
                )
            self.assertEqual(result, 0)
            readiness = json.loads(output.getvalue())
            self.assertEqual(readiness["status"], "blocked")
            self.assertEqual(readiness["verified_actual_record_count"], 0)
            self.assertFalse(readiness["can_train_candidates"])

    def test_cli_training_refuses_insufficient_candidate_and_does_not_write_registry(self) -> None:
        dataset = _write_dataset(self.directory, list(range(17)))
        approvals = _write_approvals(dataset, self.directory / "approvals.json")
        registry, artifacts, _ = _training_paths(self.directory)
        stderr = io.StringIO()
        with redirect_stderr(stderr), redirect_stdout(io.StringIO()):
            result = lifecycle_cli(
                [
                    "train-candidate",
                    "--dataset",
                    str(dataset),
                    "--approvals",
                    str(approvals),
                    "--registry",
                    str(registry),
                    "--artifacts",
                    str(artifacts),
                ]
            )
        self.assertEqual(result, 2)
        self.assertIn("blocked", stderr.getvalue().casefold())
        self.assertFalse(registry.exists())
        self.assertFalse(artifacts.exists())


if __name__ == "__main__":
    unittest.main()
