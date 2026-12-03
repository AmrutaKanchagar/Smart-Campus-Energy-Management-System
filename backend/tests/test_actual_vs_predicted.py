import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from app.cli import track_prediction_performance as performance_cli
from app.ml.actual_vs_predicted import (
    EVALUATION_FIELDS,
    build_performance_report,
)

MODEL_NAMES = (
    "persistence_baseline",
    "three_observation_moving_average",
    "calendar_month_linear_regression",
)


def _experiment_report() -> dict:
    months = [
        ("2025-01", 80, "fixture:1", "unverified_actual"),
        ("2025-02", 90, "fixture:2", "unverified_actual"),
        ("2025-03", 100, "fixture:3", "unverified_actual"),
        ("2025-04", 0, "fixture:4", "unverified_actual"),
        ("2025-05", 200, "fixture:5", "unverified_actual"),
    ]
    return {
        "experiment": {
            "name": "experimental_monthly_net_grid_consumption_forecast",
            "version": 1,
            "target": "Net Consumption (kWh)",
            "source": {"sha256": "a" * 64},
            "eligible_observation_count": len(months),
            "chronological_evaluation_prediction_count": 3,
        },
        "eligible_observations": [
            {
                "month": month,
                "net_consumption_kwh": actual,
                "source_reference": source,
                "evidence_status": status,
            }
            for month, actual, source, status in months
        ],
        "model_comparison": {
            name: {
                "n_predictions": 3,
                "mae_kwh": 0.0,
                "rmse_kwh": 0.0,
                "mape_percent": 0.0,
            }
            for name in MODEL_NAMES
        },
    }


def _evaluation_rows() -> list[dict[str, str]]:
    predictions = {
        "persistence_baseline": ["110", "10", "180"],
        "three_observation_moving_average": ["100", "0", "200"],
        "calendar_month_linear_regression": ["90", "0", "220"],
    }
    rows = []
    for index, observation in enumerate(
        _experiment_report()["eligible_observations"][2:]
    ):
        month = observation["month"]
        actual = observation["net_consumption_kwh"]
        source = observation["source_reference"]
        row = {
            "actual_month": month,
            "months_since_previous_eligible_observation": "1",
            "source_reference": source,
            "actual_net_consumption_kwh": str(actual),
        }
        row.update(
            {
                f"{model}_predicted_kwh": predictions[model][index]
                for model in MODEL_NAMES
            }
        )
        rows.append(row)
    return rows


class ActualVsPredictedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = _experiment_report()
        self.rows = _evaluation_rows()

    def test_month_level_signed_absolute_and_percentage_errors(self) -> None:
        report, comparisons = build_performance_report(self.report, self.rows)
        first = comparisons[0]
        self.assertEqual(first["month"], "2025-03")
        self.assertEqual(first["model_name"], MODEL_NAMES[0])
        self.assertEqual(first["actual_net_consumption_kwh"], 100.0)
        self.assertEqual(first["predicted_net_consumption_kwh"], 110.0)
        self.assertEqual(first["signed_error_kwh"], 10.0)
        self.assertEqual(first["absolute_error_kwh"], 10.0)
        self.assertEqual(first["absolute_percentage_error_percent"], 10.0)
        self.assertEqual(first["evidence_status"], "unverified_actual")
        self.assertEqual(report["tracking_type"], "retrospective_chronological_backtest")

    def test_mae_rmse_and_mape_are_calculated_from_saved_predictions(self) -> None:
        report, _ = build_performance_report(self.report, self.rows)
        metrics = report["exploratory_performance"]["models"][MODEL_NAMES[0]]
        self.assertEqual(metrics["mae_kwh"], 13.33)
        self.assertEqual(metrics["rmse_kwh"], 14.14)
        self.assertEqual(metrics["mape_percent"], 10.0)
        self.assertEqual(metrics["evaluated_prediction_count"], 3)

    def test_zero_actual_is_excluded_from_mape_only(self) -> None:
        report, comparisons = build_performance_report(self.report, self.rows)
        metrics = report["exploratory_performance"]["models"][MODEL_NAMES[0]]
        zero_month = next(item for item in comparisons if item["month"] == "2025-04")
        self.assertIsNone(zero_month["absolute_percentage_error_percent"])
        self.assertEqual(metrics["mape_included_count"], 2)
        self.assertEqual(metrics["zero_actuals_excluded_from_mape"], 1)

    def test_signed_error_direction_counts_and_exact_prediction(self) -> None:
        report, comparisons = build_performance_report(self.report, self.rows)
        signed_values = [
            row["signed_error_kwh"]
            for row in comparisons
            if row["model_name"] == MODEL_NAMES[0]
        ]
        self.assertEqual(signed_values, [10.0, 10.0, -20.0])
        metrics = report["exploratory_performance"]["models"][MODEL_NAMES[0]]
        self.assertEqual(metrics["overprediction_count"], 2)
        self.assertEqual(metrics["underprediction_count"], 1)
        self.assertEqual(metrics["exact_prediction_count"], 0)
        exact_metrics = report["exploratory_performance"]["models"][MODEL_NAMES[1]]
        self.assertEqual(exact_metrics["exact_prediction_count"], 3)
        self.assertEqual(
            report["signed_error_interpretation"],
            {
                "positive": "overprediction",
                "negative": "underprediction",
                "zero": "exact prediction",
                "not_an_accuracy_score": True,
            },
        )

    def test_all_models_use_identical_month_sets(self) -> None:
        report, comparisons = build_performance_report(self.report, self.rows)
        self.assertEqual(report["comparison_months"], ["2025-03", "2025-04", "2025-05"])
        for model in MODEL_NAMES:
            model_rows = [row for row in comparisons if row["model_name"] == model]
            self.assertEqual([row["month"] for row in model_rows], report["comparison_months"])
            self.assertEqual(
                report["exploratory_performance"]["models"][model][
                    "evaluated_prediction_count"
                ],
                3,
            )

    def test_unverified_comparisons_are_exploratory_not_official(self) -> None:
        report, _ = build_performance_report(self.report, self.rows)
        self.assertEqual(
            report["exploratory_performance"]["status"],
            "exploratory_unverified",
        )
        self.assertEqual(
            report["official_verified_performance"]["status"],
            "insufficient_verified_data",
        )
        self.assertIsNone(report["official_verified_performance"]["metrics"])

    def test_verified_records_are_used_for_official_metrics(self) -> None:
        self.report["eligible_observations"][3]["evidence_status"] = "verified_actual"
        report, _ = build_performance_report(self.report, self.rows)
        official = report["official_verified_performance"]
        self.assertEqual(official["verified_comparison_count"], 1)
        self.assertEqual(official["comparison_months"], ["2025-04"])
        self.assertEqual(
            official["metrics"][MODEL_NAMES[0]]["evaluated_prediction_count"],
            1,
        )
        self.assertEqual(
            official["metrics"][MODEL_NAMES[0]]["mae_kwh"],
            10.0,
        )
        self.assertEqual(
            report["exploratory_performance"]["comparison_months"],
            ["2025-03", "2025-05"],
        )

    def test_estimated_missing_and_rejected_records_never_enter_results(self) -> None:
        for status in ("estimated", "missing", "rejected"):
            with self.subTest(status=status):
                report = _experiment_report()
                report["eligible_observations"][2]["evidence_status"] = status
                with self.assertRaisesRegex(ValueError, "ineligible records"):
                    build_performance_report(report, _evaluation_rows())

    def test_no_verified_records_has_null_official_metrics(self) -> None:
        report, _ = build_performance_report(self.report, self.rows)
        official = report["official_verified_performance"]
        self.assertEqual(official["status"], "insufficient_verified_data")
        self.assertEqual(official["verified_comparison_count"], 0)
        self.assertIsNone(official["metrics"])

    def test_duplicate_and_invalid_months_are_rejected(self) -> None:
        duplicate_rows = _evaluation_rows()
        duplicate_rows[1]["actual_month"] = duplicate_rows[0]["actual_month"]
        with self.assertRaisesRegex(ValueError, "Duplicate evaluation month"):
            build_performance_report(self.report, duplicate_rows)

        invalid_rows = _evaluation_rows()
        invalid_rows[0]["actual_month"] = "2025-13"
        with self.assertRaisesRegex(ValueError, "valid YYYY-MM"):
            build_performance_report(self.report, invalid_rows)

    def test_missing_model_prediction_is_rejected(self) -> None:
        rows = _evaluation_rows()
        del rows[0][f"{MODEL_NAMES[2]}_predicted_kwh"]
        with self.assertRaisesRegex(ValueError, "missing required field"):
            build_performance_report(self.report, rows)

    def test_negative_nan_and_infinite_values_are_rejected(self) -> None:
        for value in ("-1", "NaN", "Infinity", "-Infinity"):
            with self.subTest(value=value):
                rows = _evaluation_rows()
                rows[0][f"{MODEL_NAMES[0]}_predicted_kwh"] = value
                expected = "nonnegative" if value == "-1" else "finite"
                with self.assertRaisesRegex(ValueError, expected):
                    build_performance_report(self.report, rows)

    def test_negative_and_nonfinite_actuals_are_rejected(self) -> None:
        for value in ("-1", "NaN", "Infinity"):
            with self.subTest(value=value):
                rows = _evaluation_rows()
                rows[0]["actual_net_consumption_kwh"] = value
                expected = "nonnegative" if value == "-1" else "finite"
                with self.assertRaisesRegex(ValueError, expected):
                    build_performance_report(self.report, rows)

    def test_actual_mismatch_and_source_reference_mismatch_are_rejected(self) -> None:
        rows = _evaluation_rows()
        rows[0]["actual_net_consumption_kwh"] = "100.02"
        with self.assertRaisesRegex(ValueError, "does not match"):
            build_performance_report(self.report, rows)

        rows = _evaluation_rows()
        rows[0]["source_reference"] = "wrong:source"
        with self.assertRaisesRegex(ValueError, "source reference"):
            build_performance_report(self.report, rows)

    def test_actual_difference_within_shared_tolerance_is_accepted(self) -> None:
        rows = _evaluation_rows()
        rows[0]["actual_net_consumption_kwh"] = "100.01"
        report, _ = build_performance_report(self.report, rows)
        self.assertEqual(report["comparison_month_count"], 3)

    def test_month_missing_from_eligible_observations_is_rejected(self) -> None:
        rows = _evaluation_rows()
        rows[0]["actual_month"] = "2025-06"
        with self.assertRaisesRegex(ValueError, "not an eligible observation"):
            build_performance_report(self.report, rows)

    def test_invalid_ordering_and_gap_metadata_are_rejected(self) -> None:
        rows = _evaluation_rows()
        rows[1], rows[0] = rows[0], rows[1]
        with self.assertRaisesRegex(ValueError, "chronologically ordered"):
            build_performance_report(self.report, rows)

        rows = _evaluation_rows()
        rows[0]["months_since_previous_eligible_observation"] = "2"
        with self.assertRaisesRegex(ValueError, "invalid gap metadata"):
            build_performance_report(self.report, rows)

    def test_input_files_remain_unchanged_and_outputs_are_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            experiment_path = directory / "experiment.json"
            evaluation_path = directory / "evaluation.csv"
            output_json = directory / "performance.json"
            output_csv = directory / "tracking.csv"
            experiment_bytes = json.dumps(self.report).encode()
            experiment_path.write_bytes(experiment_bytes)
            with evaluation_path.open("w", encoding="utf-8", newline="") as output:
                writer = csv.DictWriter(output, fieldnames=EVALUATION_FIELDS)
                writer.writeheader()
                writer.writerows(self.rows)
            evaluation_bytes = evaluation_path.read_bytes()

            args = [
                "--experiment-json", str(experiment_path),
                "--evaluation-csv", str(evaluation_path),
                "--performance-json", str(output_json),
                "--tracking-csv", str(output_csv),
            ]
            for _ in range(2):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(performance_cli.main(args), 0)
                if _ == 0:
                    first_json = output_json.read_bytes()
                    first_csv = output_csv.read_bytes()
                else:
                    self.assertEqual(output_json.read_bytes(), first_json)
                    self.assertEqual(output_csv.read_bytes(), first_csv)
            self.assertEqual(experiment_path.read_bytes(), experiment_bytes)
            self.assertEqual(evaluation_path.read_bytes(), evaluation_bytes)
            self.assertEqual(len(json.loads(first_json)["month_level_comparisons"]), 9)
            with output_csv.open(encoding="utf-8", newline="") as output:
                self.assertEqual(len(list(csv.DictReader(output))), 9)

    def test_cli_defaults_are_repository_relative_from_backend_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            input_path = directory / "experiment.json"
            evaluation_path = directory / "evaluation.csv"
            output_json = directory / "performance.json"
            output_csv = directory / "tracking.csv"
            input_path.write_text(json.dumps(self.report), encoding="utf-8")
            with evaluation_path.open("w", encoding="utf-8", newline="") as output:
                writer = csv.DictWriter(output, fieldnames=EVALUATION_FIELDS)
                writer.writeheader()
                writer.writerows(self.rows)
            with (
                patch.object(performance_cli, "DEFAULT_EXPERIMENT_JSON", input_path),
                patch.object(performance_cli, "DEFAULT_EVALUATION_CSV", evaluation_path),
                patch.object(performance_cli, "DEFAULT_PERFORMANCE_JSON", output_json),
                patch.object(performance_cli, "DEFAULT_TRACKING_CSV", output_csv),
                patch.object(performance_cli, "ORIGINAL_EXPERIMENT_JSON", directory / "original.json"),
                patch.object(performance_cli, "ORIGINAL_EVALUATION_CSV", directory / "original.csv"),
                patch("pathlib.Path.cwd", return_value=performance_cli.REPOSITORY_ROOT / "backend"),
                redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(performance_cli.main([]), 0)
            self.assertTrue(output_json.exists())
            self.assertTrue(output_csv.exists())
        self.assertEqual(
            performance_cli.DEFAULT_EXPERIMENT_JSON,
            performance_cli.REPOSITORY_ROOT
            / "reports/experimental_monthly_net_consumption.json",
        )

    def test_cli_refuses_to_overwrite_inputs_or_original_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            experiment_path = directory / "experiment.json"
            evaluation_path = directory / "evaluation.csv"
            experiment_path.write_text(json.dumps(self.report), encoding="utf-8")
            evaluation_path.write_text("", encoding="utf-8")
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                result = performance_cli.main(
                    [
                        "--experiment-json", str(experiment_path),
                        "--evaluation-csv", str(evaluation_path),
                        "--performance-json", str(experiment_path),
                        "--tracking-csv", str(directory / "tracking.csv"),
                    ]
                )
            self.assertEqual(result, 2)
            self.assertIn("must not overwrite", stderr.getvalue())

    def test_cli_outputs_a_concise_evidence_summary(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            experiment_path = directory / "experiment.json"
            evaluation_path = directory / "evaluation.csv"
            output_json = directory / "performance.json"
            output_csv = directory / "tracking.csv"
            experiment_path.write_text(json.dumps(self.report), encoding="utf-8")
            with evaluation_path.open("w", encoding="utf-8", newline="") as output:
                writer = csv.DictWriter(output, fieldnames=EVALUATION_FIELDS)
                writer.writeheader()
                writer.writerows(self.rows)
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                result = performance_cli.main(
                    [
                        "--experiment-json", str(experiment_path),
                        "--evaluation-csv", str(evaluation_path),
                        "--performance-json", str(output_json),
                        "--tracking-csv", str(output_csv),
                    ]
                )
            self.assertEqual(result, 0)
            self.assertIn("3 comparison months", stdout.getvalue())
            self.assertIn("insufficient_verified_data", stdout.getvalue())


if __name__ == "__main__":
    unittest.main()
