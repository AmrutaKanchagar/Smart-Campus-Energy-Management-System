import csv
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

from openpyxl import Workbook

from app.cli.validate_dataset import main
from app.services.dataset_ingestion import (
    DatasetIngestionError,
    read_dataset,
)
from app.services.dataset_validation import (
    build_import_preview,
    validate_dataset,
)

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


def valid_row(
    month: str = "Jan 2025",
    start: str = "2025-01-01",
    end: str = "2025-02-01",
) -> dict[str, str]:
    return {
        "Month": month,
        "Billing From": start,
        "Billing To (Reading Date)": end,
        "Import Rdg - Present": "20",
        "Import Rdg - Previous": "10",
        "Export Rdg - Present": "2",
        "Export Rdg - Previous": "1",
        "Meter Constant": "10",
        "Import Units (kWh)": "100",
        "Export Units (kWh)": "10",
        "Net Consumption (kWh)": "90",
        "Total Bill (Rs)": "31",
        "Fixed Charges (Rs)": "10",
        "Energy Charges (Rs)": "20",
        "Tax (Rs)": "1",
        "Arrears (Rs)": "0",
        "Credits & Adj. - IOD (Rs)": "0",
        "Net Payable (Rs)": "31",
        "Notes": "",
        "Verification Status": "verified",
    }


class DatasetValidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def write_csv(self, rows: list[dict[str, str]], headers=HEADERS) -> Path:
        path = self.directory / "fixture.csv"
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(
                output, fieldnames=headers, extrasaction="ignore"
            )
            writer.writeheader()
            writer.writerows(rows)
        return path

    def test_csv_validation_accepts_verified_consistent_record(self) -> None:
        dataset = read_dataset(self.write_csv([valid_row()]))
        report = validate_dataset(dataset)

        self.assertEqual(len(report.records), 1)
        self.assertEqual(report.records[0].validation_status, "valid")
        self.assertEqual(report.records[0].evidence_status, "verified_actual")
        self.assertEqual(report.aggregates["verified_actual"]["totals"]["net_kwh"], "90")
        line_items = [
            item
            for item in build_import_preview(report)
            if item["record_type"] == "bill_line_items"
        ]
        self.assertTrue(line_items)
        self.assertEqual(line_items[-1]["payload"]["component_type"], "total_payable")
        self.assertEqual(line_items[-1]["payload"]["line_number"], len(line_items))

    def test_unverified_actual_can_be_exploratory_without_database_eligibility(self) -> None:
        row = valid_row()
        row["Verification Status"] = "unverified"
        report = validate_dataset(read_dataset(self.write_csv([row])))
        record = report.records[0]
        preview = build_import_preview(report)

        self.assertTrue(record.exploratory_training_eligible)
        self.assertEqual(record.exploratory_training_status, "eligible")
        self.assertEqual(record.evidence_status, "unverified_actual")
        self.assertEqual(report.aggregates["model_training_records"], 0)
        self.assertEqual(report.aggregates["exploratory_training_candidates"], 1)
        self.assertEqual(
            report.to_dict()["summary"]["exploratory_training_candidates"], 1
        )
        self.assertTrue(
            any(
                item["record_type"] == "energy_readings"
                and not item["eligible_for_database"]
                for item in preview
            )
        )

    def test_financial_warnings_do_not_exclude_exploratory_candidate(self) -> None:
        row = valid_row()
        row["Verification Status"] = "unverified"
        row["Total Bill (Rs)"] = "32"
        row["Net Payable (Rs)"] = "33"
        report = validate_dataset(read_dataset(self.write_csv([row])))
        record = report.records[0]

        self.assertEqual(record.validation_status, "review")
        self.assertTrue(record.exploratory_training_eligible)
        self.assertTrue(
            any("bill_component_total_mismatch" in reason
                for reason in record.exploratory_training_reasons)
        )
        self.assertTrue(
            any("net_payable_mismatch" in reason
                for reason in record.exploratory_training_reasons)
        )

    def test_meter_continuity_mismatch_excludes_exploratory_candidate(self) -> None:
        january = valid_row()
        january["Verification Status"] = "unverified"
        february = valid_row("Feb 2025", "2025-02-01", "2025-03-01")
        february.update(
            {
                "Verification Status": "unverified",
                "Import Rdg - Previous": "21",
                "Import Rdg - Present": "31",
                "Export Rdg - Previous": "2",
                "Export Rdg - Present": "3",
            }
        )
        report = validate_dataset(
            read_dataset(self.write_csv([january, february]))
        )

        self.assertTrue(report.records[0].exploratory_training_eligible)
        self.assertFalse(report.records[1].exploratory_training_eligible)
        self.assertTrue(
            any(
                "meter_reading_continuity_mismatch" in reason
                for reason in report.records[1].exploratory_training_reasons
            )
        )
        self.assertEqual(report.aggregates["exploratory_training_candidates"], 1)

    def test_estimates_are_separate_from_verified_aggregates_and_not_eligible(self) -> None:
        estimated = valid_row("Jun 2026", "2026-06-01", "2026-07-01")
        estimated.update(
            {
                "Import Rdg - Present": "1201.43",
                "Import Rdg - Previous": "1179.99",
                "Export Rdg - Present": "423.4",
                "Export Rdg - Previous": "422.18",
                "Meter Constant": "3000",
                "Import Units (kWh)": "64320",
                "Export Units (kWh)": "3660",
                "Net Consumption (kWh)": "60660",
                "Total Bill (Rs)": "",
                "Fixed Charges (Rs)": "",
                "Energy Charges (Rs)": "",
                "Tax (Rs)": "",
                "Net Payable (Rs)": "",
                "Notes": "BILL NOT PROVIDED; readings are inferred from adjacent bills.",
                "Verification Status": "",
            }
        )
        report = validate_dataset(read_dataset(self.write_csv([estimated])))
        preview = build_import_preview(report)

        self.assertEqual(report.records[0].evidence_status, "estimated")
        self.assertFalse(report.records[0].exploratory_training_eligible)
        self.assertEqual(report.aggregates["estimated"]["totals"]["net_kwh"], "60660")
        self.assertEqual(report.aggregates["verified_actual"]["record_count"], 0)
        self.assertEqual(report.aggregates["model_training_records"], 0)
        self.assertTrue(
            any(item["record_type"] == "estimated_comparison_only" for item in preview)
        )
        self.assertFalse(any(item["eligible_for_database"] for item in preview))
        self.assertFalse(
            any(item["record_type"] == "energy_readings" for item in preview)
        )
        self.assertFalse(
            any(item["record_type"] == "monthly_bills" for item in preview)
        )

    def test_negative_register_delta_and_consumption_are_rejected(self) -> None:
        row = valid_row()
        row["Import Rdg - Present"] = "9"
        row["Import Units (kWh)"] = "-10"
        report = validate_dataset(read_dataset(self.write_csv([row])))

        self.assertEqual(report.records[0].validation_status, "rejected")
        self.assertFalse(report.records[0].exploratory_training_eligible)
        codes = {finding.code for finding in report.records[0].findings}
        self.assertIn("cumulative_reading_decreased", codes)
        self.assertIn("negative_consumption", codes)

    def test_invalid_multiplier_is_rejected(self) -> None:
        row = valid_row()
        row["Meter Constant"] = "0"
        report = validate_dataset(read_dataset(self.write_csv([row])))

        self.assertEqual(report.records[0].validation_status, "rejected")
        self.assertIn(
            "invalid_meter_multiplier",
            {finding.code for finding in report.records[0].findings},
        )

    def test_invalid_date_and_numeric_types_are_reported(self) -> None:
        row = valid_row()
        row["Billing From"] = "not-a-date"
        row["Import Rdg - Present"] = "not-a-number"
        report = validate_dataset(read_dataset(self.write_csv([row])))

        codes = {finding.code for finding in report.records[0].findings}
        self.assertIn("invalid_date", codes)
        self.assertIn("invalid_numeric_value", codes)
        self.assertEqual(report.records[0].validation_status, "rejected")

    def test_verified_status_conflicting_with_estimate_note_is_not_aggregated(self) -> None:
        row = valid_row()
        row["Notes"] = "This value is estimated from adjacent readings."
        report = validate_dataset(read_dataset(self.write_csv([row])))

        self.assertEqual(report.records[0].evidence_status, "estimated")
        self.assertIn(
            "evidence_status_conflict",
            {finding.code for finding in report.records[0].findings},
        )
        self.assertEqual(report.aggregates["verified_actual"]["record_count"], 0)
        self.assertEqual(report.aggregates["estimated"]["record_count"], 1)

    def test_formula_mismatch_is_reported_without_replacing_source(self) -> None:
        row = valid_row()
        row["Verification Status"] = "unverified"
        row["Import Units (kWh)"] = "99"
        report = validate_dataset(read_dataset(self.write_csv([row])))

        self.assertEqual(
            report.records[0].source.value("Import Units (kWh)"), "99"
        )
        self.assertFalse(report.records[0].exploratory_training_eligible)
        self.assertIn(
            "consumption_calculation_mismatch",
            {finding.code for finding in report.records[0].findings},
        )

    def test_duplicate_periods_and_overlaps_are_reported(self) -> None:
        first = valid_row()
        duplicate = valid_row()
        overlapping = valid_row("Feb 2025", "2025-01-15", "2025-03-01")
        report = validate_dataset(
            read_dataset(self.write_csv([first, duplicate, overlapping]))
        )

        self.assertEqual(len(report.duplicate_records), 1)
        codes = {finding.code for finding in report.findings}
        self.assertIn("duplicate_billing_period", codes)
        self.assertIn("overlapping_billing_periods", codes)
        self.assertTrue(
            all(not item.exploratory_training_eligible for item in report.records)
        )

    def test_overlapping_periods_exclude_both_records(self) -> None:
        first = valid_row()
        first["Verification Status"] = "unverified"
        overlapping = valid_row("Jan 2025", "2025-01-15", "2025-02-15")
        overlapping["Verification Status"] = "unverified"
        report = validate_dataset(
            read_dataset(self.write_csv([first, overlapping]))
        )

        self.assertTrue(
            all(not item.exploratory_training_eligible for item in report.records)
        )
        self.assertTrue(
            all(
                any(
                    "overlapping_billing_periods" in reason
                    for reason in item.exploratory_training_reasons
                )
                for item in report.records
            )
        )

    def test_missing_month_and_meter_continuity_are_reported(self) -> None:
        january = valid_row(end="2025-03-01")
        march = valid_row("Mar 2025", "2025-03-01", "2025-04-01")
        march.update(
            {
                "Import Rdg - Previous": "21",
                "Import Rdg - Present": "31",
                "Export Rdg - Previous": "2",
                "Export Rdg - Present": "3",
                "Import Units (kWh)": "100",
                "Export Units (kWh)": "10",
                "Net Consumption (kWh)": "90",
            }
        )
        report = validate_dataset(
            read_dataset(self.write_csv([january, march]))
        )

        self.assertEqual(report.missing_months, ["2025-02"])
        self.assertTrue(
            any(
                item.code == "meter_reading_continuity_mismatch"
                for item in report.meter_continuity_warnings
            )
        )

    def test_financial_reconciliation_difference_is_reported(self) -> None:
        row = valid_row()
        row["Total Bill (Rs)"] = "32"
        row["Net Payable (Rs)"] = "32"
        report = validate_dataset(read_dataset(self.write_csv([row])))

        self.assertEqual(len(report.financial_discrepancies), 1)
        self.assertEqual(
            report.financial_discrepancies[0].code,
            "bill_component_total_mismatch",
        )

    def test_payable_difference_and_missing_values_are_reported(self) -> None:
        row = valid_row()
        row["Net Payable (Rs)"] = "33"
        row["Verification Status"] = "unverified"
        row["Export Rdg - Present"] = ""
        report = validate_dataset(read_dataset(self.write_csv([row])))

        codes = {finding.code for finding in report.records[0].findings}
        self.assertIn("net_payable_mismatch", codes)
        self.assertIn("missing_required_value", codes)
        self.assertIn("Export Rdg - Present", report.records[0].missing_fields)
        self.assertFalse(report.records[0].exploratory_training_eligible)
        self.assertTrue(
            any(
                "required_numeric_value_missing_or_invalid" in reason
                for reason in report.records[0].exploratory_training_reasons
            )
        )

    def test_estimated_values_in_summary_totals_and_average_are_flagged(self) -> None:
        estimated = valid_row("Feb 2025", "2025-02-01", "2025-03-01")
        estimated.update(
            {
                "Import Rdg - Present": "20",
                "Import Rdg - Previous": "10",
                "Export Rdg - Present": "2",
                "Export Rdg - Previous": "1",
                "Import Units (kWh)": "200",
                "Export Units (kWh)": "10",
                "Net Consumption (kWh)": "190",
                "Total Bill (Rs)": "",
                "Fixed Charges (Rs)": "",
                "Energy Charges (Rs)": "",
                "Tax (Rs)": "",
                "Net Payable (Rs)": "",
                "Notes": "Inferred estimate; original bill missing",
                "Verification Status": "",
            }
        )
        dataset = read_dataset(self.write_csv([valid_row(), estimated]))
        dataset.metadata["summary"] = {
            "annual_totals": {
                2025: {"import_kwh": 300, "export_kwh": 20, "net_kwh": 280}
            },
            "averages": {"import_kwh": 300, "export_kwh": 20, "net_kwh": 280},
        }

        report = validate_dataset(dataset)
        codes = {finding.code for finding in report.findings}

        self.assertIn("estimated_values_in_source_summary_totals", codes)
        self.assertIn("estimated_values_in_source_summary_average", codes)

    def test_excel_reader_locates_headings_and_preserves_source_reference(self) -> None:
        path = self.directory / "fixture.xlsx"
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "Bill Details"
        worksheet["A2"] = "Solar k ="
        worksheet["B2"] = 160
        worksheet.append([])
        worksheet.append([])
        worksheet.append(HEADERS)
        worksheet.append([valid_row()[heading] for heading in HEADERS])
        workbook.save(path)

        dataset = read_dataset(path)

        self.assertEqual(dataset.metadata["header_row"], 5)
        self.assertEqual(dataset.metadata["solar_multiplier"], 160.0)
        self.assertEqual(len(dataset.records), 1)
        self.assertIn("Bill Details!A6", dataset.records[0].source_reference)

    def test_missing_required_columns_fail_clearly(self) -> None:
        path = self.write_csv([valid_row()], headers=["Month", "Billing From"])

        with self.assertRaises(DatasetIngestionError):
            read_dataset(path)

    def test_cli_writes_local_report_and_preview_without_database(self) -> None:
        source = self.directory / "fixture.xlsx"
        workbook = Workbook()
        worksheet = workbook.active
        worksheet.title = "Bill Details"
        for column, heading in enumerate(HEADERS, start=1):
            worksheet.cell(row=4, column=column, value=heading)
        row = valid_row()
        for column, heading in enumerate(HEADERS, start=1):
            worksheet.cell(row=5, column=column, value=row[heading])
        workbook.save(source)

        report_path = self.directory / "report.json"
        preview_path = self.directory / "preview.csv"
        output = StringIO()
        with redirect_stdout(output):
            result = main(
                [
                    "--input",
                    str(source),
                    "--report",
                    str(report_path),
                    "--preview",
                    str(preview_path),
                ]
            )

        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(result, 0)
        self.assertEqual(report["summary"]["total_records_examined"], 1)
        self.assertEqual(report["summary"]["database_insertions_performed"], 0)
        self.assertTrue(preview_path.is_file())
        self.assertIn("Database writes: none", output.getvalue())


if __name__ == "__main__":
    unittest.main()
