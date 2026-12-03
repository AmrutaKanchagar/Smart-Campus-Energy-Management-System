import csv
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.ml.experimental_monthly_forecast import (
    EvaluationPrediction,
    PERSISTENCE,
    _metrics,
    build_experiment_report,
    eligible_observations,
    run_experiment,
)
from app.services.dataset_ingestion import read_dataset
from app.services.dataset_validation import validate_dataset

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
    "Verification Status",
    "Notes",
]


def _month_start(month_index: int) -> date:
    year, month = divmod(month_index, 12)
    return date(2025 + year, month + 1, 1)


def _fixture_rows(month_indexes: list[int]) -> list[dict[str, str]]:
    rows = []
    import_reading = 1000
    export_reading = 500
    for ordinal, month_index in enumerate(month_indexes):
        start = _month_start(month_index)
        end = (
            date(start.year + 1, 1, 1)
            if start.month == 12
            else date(start.year, start.month + 1, 1)
        )
        net = 1000 + month_index * 25 + ordinal * 100
        import_units = net + 100
        export_units = 100
        rows.append(
            {
                "Month": start.strftime("%b %Y"),
                "Billing From": start.isoformat(),
                "Billing To (Reading Date)": end.isoformat(),
                "Import Rdg - Previous": str(import_reading),
                "Import Rdg - Present": str(import_reading + import_units),
                "Export Rdg - Previous": str(export_reading),
                "Export Rdg - Present": str(export_reading + export_units),
                "Meter Constant": "1",
                "Import Units (kWh)": str(import_units),
                "Export Units (kWh)": str(export_units),
                "Net Consumption (kWh)": str(net),
                "Verification Status": "unverified",
                "Notes": "",
            }
        )
        import_reading += import_units
        export_reading += export_units
    return rows


class ExperimentalMonthlyForecastTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _write_csv(self, rows: list[dict[str, str]]) -> Path:
        path = self.directory / "fixture.csv"
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=HEADERS)
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_expanding_evaluation_preserves_gaps_and_calendar_months(self) -> None:
        path = self._write_csv(_fixture_rows([0, 1, 2, 4, 5, 7]))
        report = validate_dataset(read_dataset(path))

        experiment, predictions = build_experiment_report(
            report,
            initial_training_window=3,
            forecast_month=date(2025, 9, 1),
        )

        self.assertEqual(len(predictions), 3)
        self.assertEqual(
            [row.actual_month.strftime("%Y-%m") for row in predictions],
            ["2025-05", "2025-06", "2025-08"],
        )
        self.assertEqual(
            [
                row.months_since_previous_eligible_observation
                for row in predictions
            ],
            [2, 1, 2],
        )
        self.assertEqual(
            experiment["experiment"][
                "calendar_months_without_an_eligible_observation"
            ],
            ["2025-04", "2025-07"],
        )
        self.assertEqual(
            experiment["selection"]["model_name"],
            PERSISTENCE,
        )

    def test_estimated_record_is_not_used_and_outputs_are_written(self) -> None:
        rows = _fixture_rows(list(range(12)))
        rows[5]["Notes"] = "Estimated from adjacent bills."
        rows[5]["Verification Status"] = ""
        path = self._write_csv(rows)
        original_bytes = path.read_bytes()
        report_path = self.directory / "report.json"
        csv_path = self.directory / "evaluation.csv"

        result = run_experiment(
            path,
            report_path,
            csv_path,
            initial_training_window=10,
        )

        self.assertEqual(result["experiment"]["eligible_observation_count"], 11)
        self.assertEqual(result["experiment"]["excluded_record_count"], 1)
        self.assertEqual(
            result["future_forecast"]["forecast_month"], "2026-11"
        )
        self.assertEqual(
            result["future_forecast"]["training_observation_count"], 11
        )
        self.assertTrue(report_path.is_file())
        self.assertTrue(csv_path.is_file())
        self.assertEqual(path.read_bytes(), original_bytes)
        with csv_path.open(encoding="utf-8", newline="") as output:
            self.assertEqual(len(list(csv.DictReader(output))), 1)
        self.assertFalse(result["production_separation"]["production_promotion"])
        self.assertEqual(result["production_separation"]["database_writes"], 0)

    def test_eligible_target_must_reconcile_before_use(self) -> None:
        rows = _fixture_rows([0, 1, 2])
        rows[0]["Net Consumption (kWh)"] = "1000.005"
        path = self._write_csv(rows)
        report = validate_dataset(read_dataset(path))
        self.assertTrue(report.records[0].exploratory_training_eligible)
        self.assertEqual(
            eligible_observations(report)[0].net_consumption_kwh,
            Decimal("1000.005"),
        )

        record = report.records[0]
        record.source.raw_values["Net Consumption (kWh)"] = "9999"
        record.exploratory_training_eligible = True

        with self.assertRaisesRegex(ValueError, "does not reconcile"):
            eligible_observations(report)

    def test_mape_excludes_zero_actuals_and_is_null_if_all_are_zero(self) -> None:
        nonzero_rows = [
            EvaluationPrediction(
                actual_month=date(2025, 1, 1),
                months_since_previous_eligible_observation=1,
                source_reference="fixture:1",
                actual_kwh=Decimal("0"),
                predictions={PERSISTENCE: Decimal("10")},
            ),
            EvaluationPrediction(
                actual_month=date(2025, 2, 1),
                months_since_previous_eligible_observation=1,
                source_reference="fixture:2",
                actual_kwh=Decimal("100"),
                predictions={PERSISTENCE: Decimal("110")},
            ),
        ]
        metrics = _metrics(nonzero_rows, PERSISTENCE)

        self.assertEqual(metrics["n_predictions"], 2)
        self.assertEqual(metrics["mape_defined_predictions"], 1)
        self.assertEqual(metrics["zero_actuals_excluded_from_mape"], 1)
        self.assertEqual(metrics["mape_percent"], 10.0)

        zero_metrics = _metrics(
            [nonzero_rows[0]],
            PERSISTENCE,
        )
        self.assertIsNone(zero_metrics["mape_percent"])


if __name__ == "__main__":
    unittest.main()
