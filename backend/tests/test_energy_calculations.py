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

    def write_csv(self, row: dict[str, str]) -> Path:
        path = self.directory / "fixture.csv"
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=HEADERS)
            writer.writeheader()
            writer.writerow(row)
        return path

    def report_for(self, row: dict[str, str], solar_multiplier=160) -> dict:
        dataset = read_dataset(self.write_csv(row))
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

    def test_negative_register_difference_is_reported(self) -> None:
        row = valid_row()
        row["Import Rdg - Present"] = "9"
        record = self.record_from(self.report_for(row))
        imported = record["calculated"]["grid"]["import"]

        self.assertEqual(imported["status"], "invalid_register_difference")
        self.assertEqual(imported["calculated_consumption_kwh"], -10)
        self.assertIn(
            "negative_register_difference",
            [warning["code"] for warning in record["warnings"]],
        )

    def test_estimated_record_remains_separate_from_actual_totals(self) -> None:
        row = valid_row()
        row["Verification Status"] = "estimated"
        row["Notes"] = "Estimated values; no bill was provided."
        report = self.report_for(row)
        record = self.record_from(report)

        self.assertEqual(record["evidence_status"], "estimated")
        self.assertFalse(
            report["calculated_totals_by_evidence_status"]["estimated"][
                "included_as_actual"
            ]
        )
        self.assertEqual(
            report["calculated_totals_by_evidence_status"]["unverified_actual"][
                "record_count"
            ],
            0,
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
