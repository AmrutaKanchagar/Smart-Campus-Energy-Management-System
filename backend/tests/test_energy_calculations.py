import csv
import hashlib
import tempfile
import unittest
from pathlib import Path

from openpyxl import Workbook

from app.services.dataset_ingestion import read_dataset
from app.services.dataset_validation import BILL_COMPONENT_FIELDS, validate_dataset
from app.services.energy_calculations import calculate_energy_report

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
    "Solar Rdg - Present",
    "Solar Rdg - Previous",
    "Solar Generated (kWh)",
    *BILL_COMPONENT_FIELDS,
    "Total Bill (Rs)",
    "Arrears (Rs)",
    "Credits & Adj. - IOD (Rs)",
    "Net Payable (Rs)",
    "Notes",
    "Verification Status",
]


def valid_row() -> dict[str, str]:
    row = {
        "Month": "Jan 2025",
        "Billing From": "2025-01-01",
        "Billing To (Reading Date)": "2025-02-01",
        "Import Rdg - Present": "20",
        "Import Rdg - Previous": "10",
        "Export Rdg - Present": "2",
        "Export Rdg - Previous": "1",
        "Meter Constant": "10",
        "Import Units (kWh)": "100",
        "Export Units (kWh)": "10",
        "Net Consumption (kWh)": "90",
        "Solar Rdg - Present": "2",
        "Solar Rdg - Previous": "1",
        "Solar Generated (kWh)": "160",
        "Total Bill (Rs)": "31",
        "Arrears (Rs)": "0",
        "Credits & Adj. - IOD (Rs)": "0",
        "Net Payable (Rs)": "31",
        "Notes": "",
        "Verification Status": "unverified",
    }
    row.update({field: "0" for field in BILL_COMPONENT_FIELDS})
    row.update(
        {
            "Fixed Charges (Rs)": "10",
            "Energy Charges (Rs)": "20",
            "Tax (Rs)": "1",
        }
    )
    return row


class EnergyCalculationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp_dir.name)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def write_csv(self, rows: dict[str, str] | list[dict[str, str]]) -> Path:
        path = self.directory / "fixture.csv"
        if isinstance(rows, dict):
            rows = [rows]
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=HEADERS)
            writer.writeheader()
            writer.writerows(rows)
        return path

    def report_for(
        self, rows: dict[str, str] | list[dict[str, str]], solar_multiplier=160
    ) -> dict:
        dataset = read_dataset(self.write_csv(rows))
        dataset.metadata["solar_multiplier"] = solar_multiplier
        return calculate_energy_report(validate_dataset(dataset))

    def record_from(self, report: dict) -> dict:
        return report["records"][0]

    def test_import_export_and_net_grid_calculations_use_registers(self) -> None:
        record = self.record_from(self.report_for(valid_row()))
        grid = record["calculated"]["grid"]

        self.assertEqual(grid["import"]["calculated_consumption_kwh"], 100)
        self.assertEqual(grid["export"]["calculated_consumption_kwh"], 10)
        self.assertEqual(grid["net_grid_consumption_kwh"], 90)
        self.assertEqual(record["evidence_status"], "unverified_actual")
        self.assertEqual(
            record["source_values"]["meter_multipliers"]["import"]["value"], "10"
        )
        self.assertEqual(
            record["source_values"]["recorded_consumption"][
                "Import Units (kWh)"
            ]["value"],
            "100",
        )

    def test_solar_generation_uses_configured_multiplier(self) -> None:
        solar = self.record_from(self.report_for(valid_row()))["calculated"][
            "solar_generation"
        ]

        self.assertEqual(solar["calculated_generation_kwh"], 160)
        self.assertEqual(solar["status"], "calculated")

    def test_solar_not_read_with_zero_difference_is_ambiguous(self) -> None:
        row = valid_row()
        row["Solar Rdg - Present"] = "1"
        row["Solar Rdg - Previous"] = "1"
        row["Solar Generated (kWh)"] = "0"
        row["Notes"] = "Solar meter not read this month."
        record = self.record_from(self.report_for(row))
        solar = record["calculated"]["solar_generation"]

        self.assertEqual(solar["status"], "ambiguous_not_read")
        self.assertIsNone(solar["calculated_generation_kwh"])
        self.assertIn(
            "solar_meter_not_read_zero_difference",
            [warning["code"] for warning in record["warnings"]],
        )

    def test_missing_readings_remain_unavailable(self) -> None:
        row = valid_row()
        row["Import Rdg - Present"] = ""
        row["Solar Rdg - Present"] = ""
        record = self.record_from(self.report_for(row))

        self.assertIsNone(
            record["calculated"]["grid"]["import"][
                "calculated_consumption_kwh"
            ]
        )
        self.assertIsNone(
            record["calculated"]["solar_generation"][
                "calculated_generation_kwh"
            ]
        )
        unavailable = {
            item["field"] for item in record["unavailable_fields"]
        }
        self.assertIn("Import Rdg - Present", unavailable)
        self.assertIn("Solar Rdg - Present", unavailable)

    def test_negative_import_difference_is_diagnostic_but_not_aggregated(self) -> None:
        row = valid_row()
        row["Import Rdg - Present"] = "9"
        report = self.report_for(row)
        record = self.record_from(report)
        imported = record["calculated"]["grid"]["import"]

        self.assertEqual(imported["status"], "invalid_register_difference")
        self.assertEqual(imported["calculated_consumption_kwh"], -10)
        totals = report["calculated_totals_by_evidence_status"][
            "unverified_actual"
        ]
        self.assertIsNone(totals["import_kwh"])
        self.assertEqual(totals["import_kwh_calculated_record_count"], 0)
        self.assertIsNone(record["calculated"]["grid"]["net_grid_consumption_kwh"])
        self.assertIsNone(totals["net_kwh"])
        self.assertIn(
            "negative_register_difference",
            [warning["code"] for warning in record["warnings"]],
        )

    def test_negative_export_difference_is_diagnostic_but_not_aggregated(self) -> None:
        row = valid_row()
        row["Export Rdg - Present"] = "0"
        report = self.report_for(row)
        record = self.record_from(report)
        exported = record["calculated"]["grid"]["export"]
        totals = report["calculated_totals_by_evidence_status"][
            "unverified_actual"
        ]

        self.assertEqual(exported["status"], "invalid_register_difference")
        self.assertEqual(exported["calculated_consumption_kwh"], -10)
        self.assertIsNone(totals["export_kwh"])
        self.assertEqual(totals["export_kwh_calculated_record_count"], 0)
        self.assertIsNone(record["calculated"]["grid"]["net_grid_consumption_kwh"])
        self.assertIsNone(totals["net_kwh"])

    def test_negative_solar_difference_is_diagnostic_but_not_aggregated(self) -> None:
        row = valid_row()
        row["Solar Rdg - Present"] = "0"
        report = self.report_for(row)
        solar = self.record_from(report)["calculated"]["solar_generation"]
        totals = report["calculated_totals_by_evidence_status"][
            "unverified_actual"
        ]

        self.assertEqual(solar["status"], "invalid_register_difference")
        self.assertEqual(solar["calculated_generation_kwh"], -160)
        self.assertEqual(
            solar["aggregate_exclusion_reason"],
            "invalid_register_difference",
        )
        self.assertIsNone(totals["solar_kwh"])
        self.assertEqual(totals["solar_kwh_calculated_record_count"], 0)

    def test_solar_continuity_mismatch_is_visible_but_not_aggregated(self) -> None:
        january = valid_row()
        february = valid_row()
        february.update(
            {
                "Month": "Feb 2025",
                "Billing From": "2025-02-01",
                "Billing To (Reading Date)": "2025-03-01",
                "Solar Rdg - Previous": "1.5",
                "Solar Rdg - Present": "2.5",
            }
        )
        march = valid_row()
        march.update(
            {
                "Month": "Mar 2025",
                "Billing From": "2025-03-01",
                "Billing To (Reading Date)": "2025-04-01",
                "Solar Rdg - Previous": "2.5",
                "Solar Rdg - Present": "3.5",
            }
        )
        report = self.report_for([january, february, march])
        affected = report["records"][1]
        solar = affected["calculated"]["solar_generation"]
        totals = report["calculated_totals_by_evidence_status"][
            "unverified_actual"
        ]

        self.assertEqual(solar["calculated_generation_kwh"], 160)
        self.assertEqual(
            solar["aggregate_exclusion_reason"],
            "meter_reading_continuity_mismatch",
        )
        self.assertEqual(
            [finding["code"] for finding in solar["continuity_findings"]],
            ["meter_reading_continuity_mismatch"],
        )
        self.assertEqual(totals["solar_kwh"], 320)
        self.assertEqual(totals["solar_kwh_calculated_record_count"], 2)
        self.assertEqual(
            report["summary"]["solar_continuity_excluded_record_count"], 1
        )

    def test_estimated_june_2026_remains_separate_from_actual_totals(self) -> None:
        actual = valid_row()
        estimated = valid_row()
        estimated.update(
            {
                "Month": "Jun 2026",
                "Billing From": "2026-06-01",
                "Billing To (Reading Date)": "2026-07-01",
                "Import Rdg - Present": "1201.43",
                "Import Rdg - Previous": "1179.99",
                "Export Rdg - Present": "423.4",
                "Export Rdg - Previous": "422.18",
                "Meter Constant": "3000",
                "Import Units (kWh)": "64320",
                "Export Units (kWh)": "3660",
                "Net Consumption (kWh)": "60660",
                "Solar Rdg - Present": "",
                "Solar Rdg - Previous": "",
                "Solar Generated (kWh)": "",
                "Total Bill (Rs)": "",
                "Fixed Charges (Rs)": "",
                "Energy Charges (Rs)": "",
                "Tax (Rs)": "",
                "Net Payable (Rs)": "",
                "Notes": "BILL NOT PROVIDED; readings are inferred from adjacent bills.",
                "Verification Status": "",
            }
        )
        report = self.report_for([actual, estimated])

        self.assertEqual(report["records"][1]["evidence_status"], "estimated")
        actual_totals = report["calculated_totals_by_evidence_status"][
            "unverified_actual"
        ]
        estimated_totals = report["calculated_totals_by_evidence_status"][
            "estimated"
        ]
        self.assertEqual(actual_totals["record_count"], 1)
        self.assertEqual(estimated_totals["record_count"], 1)
        self.assertEqual(actual_totals["import_kwh"], 100)
        self.assertEqual(estimated_totals["import_kwh"], 64320)
        self.assertEqual(estimated_totals["export_kwh"], 3660)
        self.assertEqual(estimated_totals["net_kwh"], 60660)
        self.assertTrue(
            all(
                "included_as_actual" not in totals
                for totals in report["calculated_totals_by_evidence_status"].values()
            )
        )
        self.assertEqual(
            actual_totals["import_kwh_calculated_record_count"], 1
        )

    def test_bill_component_mismatch_is_reported(self) -> None:
        row = valid_row()
        row["Total Bill (Rs)"] = "32"
        record = self.record_from(self.report_for(row))
        reconciliation = record["calculated"]["bill_reconciliation"][
            "component_total"
        ]

        self.assertEqual(reconciliation["status"], "mismatch")
        self.assertEqual(reconciliation["difference_rs"], -1)
        self.assertIn(
            "bill_component_total_mismatch",
            [warning["code"] for warning in record["warnings"]],
        )

    def test_blank_bill_component_makes_reconciliation_incomplete(self) -> None:
        row = valid_row()
        row["P&G Surcharge (Rs)"] = ""
        reconciliation = self.record_from(self.report_for(row))["calculated"][
            "bill_reconciliation"
        ]["component_total"]

        self.assertEqual(reconciliation["status"], "incomplete")
        self.assertIsNone(reconciliation["component_sum_rs"])
        self.assertIsNone(reconciliation["difference_rs"])
        self.assertIsNone(
            reconciliation["components"]["P&G Surcharge (Rs)"][
                "reconciliation_contribution_rs"
            ]
        )

    def test_explicit_note_can_identify_not_applicable_component(self) -> None:
        row = valid_row()
        row["P&G Surcharge (Rs)"] = ""
        row["Notes"] = "Older bill format: no P&G surcharge line."
        reconciliation = self.record_from(self.report_for(row))["calculated"][
            "bill_reconciliation"
        ]["component_total"]

        self.assertEqual(reconciliation["status"], "reconciled")
        self.assertEqual(
            reconciliation["components"]["P&G Surcharge (Rs)"]["status"],
            "not_applicable_explicitly_noted",
        )

    def test_negative_arrears_and_credit_signs_are_preserved(self) -> None:
        row = valid_row()
        row.update(
            {
                "Fixed Charges (Rs)": "10",
                "Energy Charges (Rs)": "88",
                "Tax (Rs)": "2",
                "Total Bill (Rs)": "100",
                "Arrears (Rs)": "-10",
                "Credits & Adj. - IOD (Rs)": "-20",
                "Net Payable (Rs)": "70",
            }
        )
        record = self.record_from(self.report_for(row))
        payable = record["calculated"]["bill_reconciliation"]["net_payable"]

        self.assertEqual(
            record["source_values"]["bill_reconciliation_inputs"][
                "Arrears (Rs)"
            ]["value"],
            "-10",
        )
        self.assertEqual(payable["arrears_rs"], -10)
        self.assertEqual(payable["signed_credits_adjustments_rs"], -20)
        self.assertEqual(payable["calculated_net_payable_rs"], 70)
        self.assertEqual(payable["status"], "reconciled")

    def test_source_workbook_is_not_modified(self) -> None:
        path = self.directory / "source.xlsx"
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "Bill Details"
        sheet["A1"] = "Solar k ="
        sheet["B1"] = 160
        sheet.append([])
        sheet.append(HEADERS)
        row = valid_row()
        sheet.append([row.get(field, "") for field in HEADERS])
        workbook.save(path)
        original_hash = hashlib.sha256(path.read_bytes()).hexdigest()

        dataset = read_dataset(path, sheet_name="Bill Details")
        report = calculate_energy_report(validate_dataset(dataset))

        self.assertEqual(report["source"]["solar_multiplier"], 160)
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), original_hash)

    def test_invalid_meter_multiplier_is_not_applied(self) -> None:
        row = valid_row()
        row["Meter Constant"] = "0"
        imported = self.record_from(self.report_for(row))["calculated"]["grid"][
            "import"
        ]

        self.assertEqual(imported["status"], "invalid_multiplier")
        self.assertIsNone(imported["calculated_consumption_kwh"])


if __name__ == "__main__":
    unittest.main()
