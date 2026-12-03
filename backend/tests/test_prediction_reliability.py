import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path

from app.cli.assess_prediction_reliability import main
from app.ml.prediction_reliability import assess_prediction_reliability

ELIGIBLE_MONTHS = [
    "2025-01",
    "2025-02",
    "2025-03",
    "2025-05",
    "2025-06",
    "2025-07",
    "2025-08",
    "2025-10",
    "2025-11",
    "2025-12",
    "2026-01",
    "2026-02",
    "2026-03",
    "2026-04",
    "2026-05",
    "2026-07",
    "2026-09",
    "2026-10",
]


def current_experiment_report() -> dict:
    prediction_count = 8
    models = {
        "persistence_baseline": (10421.25, 13129.55, 19.81),
        "three_observation_moving_average": (10895.0, 13980.56, 20.74),
        "calendar_month_linear_regression": (11026.6, 13257.41, 22.26),
    }
    return {
        "experiment": {
            "name": "experimental_monthly_net_grid_consumption_forecast",
            "version": 1,
            "source": {"sha256": "a" * 64},
            "eligible_observation_count": len(ELIGIBLE_MONTHS),
            "chronological_evaluation_prediction_count": prediction_count,
            "calendar_months_without_an_eligible_observation": [
                "2025-04",
                "2025-09",
                "2026-06",
                "2026-08",
            ],
        },
        "eligible_observations": [
            {"month": month, "evidence_status": "unverified_actual"}
            for month in ELIGIBLE_MONTHS
        ],
        "model_comparison": {
            name: {
                "n_predictions": prediction_count,
                "mae_kwh": metrics[0],
                "rmse_kwh": metrics[1],
                "mape_percent": metrics[2],
            }
            for name, metrics in models.items()
        },
        "selection": {"model_name": "persistence_baseline"},
        "future_forecast": {
            "forecast_month": "2026-11",
            "last_training_month": "2026-10",
            "months_since_last_eligible_observation": 1,
        },
    }


def with_evaluation_count(report: dict, count: int) -> dict:
    updated = copy.deepcopy(report)
    updated["experiment"]["chronological_evaluation_prediction_count"] = count
    for model in updated["model_comparison"].values():
        model["n_predictions"] = count
    return updated


def with_freshness_gap(report: dict, gap: int) -> dict:
    updated = copy.deepcopy(report)
    latest = date.fromisoformat(
        updated["future_forecast"]["last_training_month"] + "-01"
    )
    month_index = latest.year * 12 + latest.month - 1 + gap
    year, month_index = divmod(month_index, 12)
    forecast_month = date(year, month_index + 1, 1)
    updated["future_forecast"]["forecast_month"] = forecast_month.strftime("%Y-%m")
    updated["future_forecast"]["months_since_last_eligible_observation"] = gap
    return updated


class PredictionReliabilityTests(unittest.TestCase):
    def test_eight_predictions_are_insufficient_evidence(self) -> None:
        assessment = assess_prediction_reliability(current_experiment_report())

        self.assertEqual(
            assessment["historical_evaluation"]["chronological_prediction_count"],
            8,
        )
        self.assertEqual(
            assessment["historical_evaluation"]["classification"],
            "insufficient_evidence",
        )
        self.assertEqual(
            assessment["overall_assessment"]["classification"],
            "insufficient_evidence",
        )
        self.assertEqual(
            assessment["historical_evaluation"]["models"]["persistence_baseline"][
                "mae_kwh"
            ],
            10421.25,
        )

    def test_unverified_evidence_is_distinguished_by_status(self) -> None:
        assessment = assess_prediction_reliability(current_experiment_report())
        evidence = assessment["evidence_quality"]

        self.assertEqual(evidence["classification"], "unverified")
        self.assertEqual(
            evidence["eligible_observation_counts_by_status"],
            {
                "verified_actual": 0,
                "unverified_actual": 18,
                "estimated": 0,
                "missing": 0,
                "rejected": 0,
            },
        )
        self.assertEqual(evidence["estimated_or_missing_training_observations"], 0)

    def test_mixed_verified_and_unverified_evidence_is_identified(self) -> None:
        report = current_experiment_report()
        report["eligible_observations"][0]["evidence_status"] = "verified_actual"
        evidence = assess_prediction_reliability(report)["evidence_quality"]

        self.assertEqual(evidence["classification"], "mixed")
        self.assertEqual(
            evidence["eligible_observation_counts_by_status"]["verified_actual"],
            1,
        )
        self.assertEqual(
            evidence["eligible_observation_counts_by_status"]["unverified_actual"],
            17,
        )

    def test_estimated_and_missing_records_cannot_be_eligible(self) -> None:
        for status in ("estimated", "missing"):
            with self.subTest(status=status):
                report = current_experiment_report()
                report["eligible_observations"][0]["evidence_status"] = status
                with self.assertRaisesRegex(ValueError, "must not appear"):
                    assess_prediction_reliability(report)

    def test_four_missing_months_are_reported_without_imputation(self) -> None:
        assessment = assess_prediction_reliability(current_experiment_report())

        self.assertEqual(
            assessment["data_continuity"]["classification"], "gaps_present"
        )
        self.assertEqual(
            assessment["data_continuity"]["missing_month_count"], 4
        )
        self.assertEqual(
            assessment["data_continuity"]["missing_months"],
            ["2025-04", "2025-09", "2026-06", "2026-08"],
        )

    def test_report_cannot_claim_no_gaps_when_eligible_months_have_gaps(self) -> None:
        report = current_experiment_report()
        report["experiment"][
            "calendar_months_without_an_eligible_observation"
        ] = []

        with self.assertRaisesRegex(ValueError, "does not match gaps derived"):
            assess_prediction_reliability(report)

    def test_incorrect_missing_month_list_is_rejected(self) -> None:
        report = current_experiment_report()
        report["experiment"][
            "calendar_months_without_an_eligible_observation"
        ] = ["2025-04", "2025-09", "2026-06"]

        with self.assertRaisesRegex(ValueError, "does not match gaps derived"):
            assess_prediction_reliability(report)

    def test_duplicate_and_invalid_missing_month_entries_are_rejected(self) -> None:
        for missing_months, message in (
            (["2025-04", "2025-04"], "duplicate month"),
            (["2025-13"], "valid calendar month"),
        ):
            with self.subTest(missing_months=missing_months):
                report = current_experiment_report()
                report["experiment"][
                    "calendar_months_without_an_eligible_observation"
                ] = missing_months

                with self.assertRaisesRegex(ValueError, message):
                    assess_prediction_reliability(report)

    def test_one_month_forecast_gap_is_classified_correctly(self) -> None:
        assessment = assess_prediction_reliability(current_experiment_report())

        self.assertEqual(
            assessment["data_freshness"]["classification"], "one_month_gap"
        )
        self.assertEqual(
            assessment["data_freshness"][
                "months_since_last_eligible_observation"
            ],
            1,
        )

    def test_zero_two_and_over_three_month_freshness_categories(self) -> None:
        expected = {
            0: "current",
            2: "stale",
            4: "very_stale",
        }
        for gap, classification in expected.items():
            with self.subTest(gap=gap):
                assessment = assess_prediction_reliability(
                    with_freshness_gap(current_experiment_report(), gap)
                )
                self.assertEqual(
                    assessment["data_freshness"]["classification"],
                    classification,
                )
                self.assertEqual(
                    assessment["data_freshness"][
                        "months_since_last_eligible_observation"
                    ],
                    gap,
                )

    def test_ten_predictions_do_not_automatically_mean_adequate(self) -> None:
        report = with_evaluation_count(current_experiment_report(), 10)
        assessment = assess_prediction_reliability(report)

        self.assertEqual(
            assessment["historical_evaluation"]["classification"],
            "evaluation_available",
        )
        self.assertEqual(
            assessment["overall_assessment"]["classification"],
            "limited_evidence",
        )
        self.assertFalse(
            all(
                item["satisfied"]
                for item in assessment["overall_assessment"]["requirements"]
            )
        )

    def test_intervals_remain_an_explicit_adequacy_requirement(self) -> None:
        report = with_evaluation_count(current_experiment_report(), 10)
        report["experiment"][
            "calendar_months_without_an_eligible_observation"
        ] = []
        first_month = date(2025, 5, 1)
        first_index = first_month.year * 12 + first_month.month - 1
        for offset, observation in enumerate(report["eligible_observations"]):
            year, month_offset = divmod(first_index + offset, 12)
            observation["month"] = f"{year:04d}-{month_offset + 1:02d}"
        for observation in report["eligible_observations"]:
            observation["evidence_status"] = "verified_actual"
        assessment = assess_prediction_reliability(report)

        self.assertEqual(
            assessment["overall_assessment"]["classification"],
            "limited_evidence",
        )
        unsatisfied = [
            item["requirement"]
            for item in assessment["overall_assessment"]["requirements"]
            if not item["satisfied"]
        ]
        self.assertEqual(
            unsatisfied, ["Validated prediction intervals are available"]
        )

    def test_prediction_intervals_and_uncertainty_ranges_are_not_generated(self) -> None:
        assessment = assess_prediction_reliability(current_experiment_report())

        self.assertFalse(
            assessment["prediction_uncertainty"][
                "validated_prediction_intervals_available"
            ]
        )
        self.assertIn(
            "eight chronological backtest predictions",
            assessment["prediction_uncertainty"]["explanation"],
        )
        forbidden_keys = {
            "confidence_percent",
            "confidence_percentage",
            "prediction_interval",
            "uncertainty_range",
            "lower_bound",
            "upper_bound",
        }

        def all_keys(value):
            if isinstance(value, dict):
                for key, nested in value.items():
                    yield key
                    yield from all_keys(nested)
            elif isinstance(value, list):
                for nested in value:
                    yield from all_keys(nested)

        self.assertTrue(forbidden_keys.isdisjoint(all_keys(assessment)))
        self.assertFalse(
            assessment["assessment_methodology"]["statistical_significance_claimed"]
        )
        self.assertFalse(
            assessment["assessment_methodology"]["weighted_reliability_score"]
        )

    def test_missing_and_malformed_fields_raise_clear_errors(self) -> None:
        missing_field_report = current_experiment_report()
        del missing_field_report["experiment"]["source"]
        with self.assertRaisesRegex(ValueError, "experiment.source"):
            assess_prediction_reliability(missing_field_report)

        malformed_metric_report = current_experiment_report()
        del malformed_metric_report["model_comparison"]["persistence_baseline"][
            "rmse_kwh"
        ]
        with self.assertRaisesRegex(ValueError, "rmse_kwh"):
            assess_prediction_reliability(malformed_metric_report)

        inconsistent_gap_report = current_experiment_report()
        inconsistent_gap_report["future_forecast"][
            "months_since_last_eligible_observation"
        ] = 2
        with self.assertRaisesRegex(ValueError, "does not match"):
            assess_prediction_reliability(inconsistent_gap_report)

    def test_assessment_is_deterministic_from_report_data(self) -> None:
        report = current_experiment_report()

        first = assess_prediction_reliability(report)
        second = assess_prediction_reliability(report)

        self.assertEqual(first, second)
        self.assertFalse(first["assessment_methodology"]["uses_system_clock"])
        self.assertNotIn("generated_at", first)

    def test_cli_writes_repeatable_json_without_modifying_input(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            input_path = directory / "experiment.json"
            output_path = directory / "reliability.json"
            input_bytes = json.dumps(current_experiment_report()).encode("utf-8")
            input_path.write_bytes(input_bytes)

            for _ in range(2):
                with redirect_stdout(io.StringIO()):
                    self.assertEqual(
                        main(
                            [
                                "--input",
                                str(input_path),
                                "--output",
                                str(output_path),
                            ]
                        ),
                        0,
                    )
                if _ == 0:
                    first_output = output_path.read_bytes()
                else:
                    self.assertEqual(output_path.read_bytes(), first_output)

            self.assertEqual(input_path.read_bytes(), input_bytes)

    def test_cli_reports_malformed_json_and_preserves_input(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            directory = Path(temp_dir)
            input_path = directory / "malformed.json"
            output_path = directory / "reliability.json"
            input_bytes = b"{not json"
            input_path.write_bytes(input_bytes)
            stderr = io.StringIO()

            with redirect_stderr(stderr):
                result = main(
                    [
                        "--input",
                        str(input_path),
                        "--output",
                        str(output_path),
                    ]
                )

            self.assertEqual(result, 2)
            self.assertIn("not valid JSON", stderr.getvalue())
            self.assertEqual(input_path.read_bytes(), input_bytes)
            self.assertFalse(output_path.exists())


if __name__ == "__main__":
    unittest.main()
