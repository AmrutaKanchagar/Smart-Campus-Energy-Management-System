import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

from app.services.database_import_writer import execute_staging_import


class FakeResult:
    def __init__(self, row=None, lastrowid=None):
        self.row = row
        self.lastrowid = lastrowid

    def mappings(self):
        return self

    def one(self):
        return self.row

    def first(self):
        return self.row


class FakeConnection:
    def __init__(self, existing_batch=None, fail_on_energy=False):
        self.existing_batch = existing_batch
        self.fail_on_energy = fail_on_energy
        self.statements = []
        self.next_id = 100

    def execute(self, statement, params=None):
        sql = str(statement)
        self.statements.append((sql, params or {}))

        if self.fail_on_energy and "INSERT INTO monthly_energy_records" in sql:
            raise RuntimeError("Simulated insert failure")

        if "SELECT id FROM data_sources" in sql:
            return FakeResult({"id": 7})

        if "SELECT id, batch_status" in sql:
            return FakeResult(self.existing_batch)

        if "INSERT INTO import_batches" in sql:
            return FakeResult(lastrowid=100)

        return FakeResult()


class FakeTransaction:
    def __init__(self, connection):
        self.connection = connection
        self.committed = False
        self.rolled_back = False

    def __enter__(self):
        return self.connection

    def __exit__(self, exc_type, exc_value, traceback):
        if exc_type:
            self.rolled_back = True
        else:
            self.committed = True
        return False


class FakeEngine:
    def __init__(self, existing_batch=None, fail_on_energy=False):
        self.connection = FakeConnection(existing_batch, fail_on_energy)
        self.transaction = FakeTransaction(self.connection)

    def begin(self):
        return self.transaction


def make_report():
    source_record = SimpleNamespace(
        source_reference="fixture.xlsx:Bill Details!A2:T2",
        raw_values={"Month": "Jan 2025"},
        formulas={},
        calculated_values={},
        value=lambda name: "Jan 2025" if name == "Month" else None,
    )

    record = SimpleNamespace(
        source=source_record,
        period_start=date(2025, 1, 1),
        period_end=date(2025, 2, 1),
        evidence_status="unverified_actual",
        validation_status="valid",
        exploratory_training_status="eligible",
        missing_fields=[],
        findings=[],
        exploratory_training_reasons=[],
    )

    finding = SimpleNamespace(
        source_reference=source_record.source_reference,
        code="test_warning",
        severity="warning",
        message="Test finding",
        fields=["Net Consumption (kWh)"],
        values={"value": 90},
    )

    report = SimpleNamespace(
        source_path="fixture.xlsx",
        source_sha256="a" * 64,
        source_format="xlsx",
        source_sheet="Bill Details",
        source_metadata={},
        records=[record],
        findings=[finding],
    )

    preview = {
        "source": {
            "idempotency_key_for_future_approved_import": "fixture-key"
        },
        "validation_summary": {
            "valid_records": 1,
            "records_requiring_review": 0,
            "rejected_records": 0,
            "estimated_records": 0,
            "verified_actual_records": 0,
        },
        "monthly_energy_candidates": [{
            "source_reference": source_record.source_reference,
            "period_start": date(2025, 1, 1),
            "period_end": date(2025, 2, 1),
            "channel": "net_consumption",
            "value": "90",
            "original_value": "90",
            "database_value": "90.0000",
            "evidence_status": "unverified_actual",
            "validation_status": "valid",
            "exploratory_training_status": "eligible",
        }],
    }
    return report, preview


class DatabaseImportWriterTests(unittest.TestCase):
    def setUp(self):
        self.report, self.preview = make_report()
        self.preview_patch = patch(
            "app.services.database_import_writer.build_database_dry_run",
            return_value=self.preview,
        )
        self.preview_patch.start()
        self.addCleanup(self.preview_patch.stop)

    def test_batch_counters_match_validation_summary(self):
        from app.services.database_import_writer import _batch_validation_counts

        counts = _batch_validation_counts({
            "valid_records": 11,
            "records_requiring_review": 11,
            "rejected_records": 0,
            "estimated_records": 1,
        })

        self.assertEqual(counts, {
            "accepted": 11,
            "review": 11,
            "rejected": 0,
            "estimated": 1,
        })

    def test_successful_write_preserves_evidence_and_staging_only_flags(self):
        engine = FakeEngine()

        result = execute_staging_import(self.report, engine=engine)

        self.assertEqual(result["status"], "completed")
        self.assertTrue(result["staging_only"])
        self.assertFalse(result["eligible_for_database"])
        self.assertFalse(result["production_training_approved"])
        self.assertTrue(engine.transaction.committed)

        statements = engine.connection.statements
        energy_insert = next(
            (sql, params) for sql, params in statements
            if "INSERT INTO monthly_energy_records" in sql
        )
        sql, params = energy_insert

        self.assertIn("FALSE", sql)
        self.assertEqual(params["evidence"], "unverified_actual")
        self.assertEqual(params["training"], "eligible")

        attestation = next(
            params for sql, params in statements
            if "INSERT INTO verification_attestations" in sql
        )
        self.assertEqual(attestation["evidence"], (
            "Workbook values were cross-checked against original "
            "college records, as reported by the project owner. "
            "This does not independently establish original utility "
            "bill verification or physical meter identity."
        ))

    def test_existing_batch_prevents_duplicate_inserts(self):
        engine = FakeEngine(
            existing_batch={"id": 55, "batch_status": "completed"}
        )

        result = execute_staging_import(self.report, engine=engine)

        self.assertEqual(result["status"], "already_imported")
        self.assertEqual(result["import_batch_id"], 55)
        self.assertEqual(result["new_records_written"], 0)
        self.assertTrue(engine.transaction.committed)

        inserted = [
            sql for sql, _ in engine.connection.statements
            if "INSERT INTO source_monthly_records" in sql
            or "INSERT INTO monthly_energy_records" in sql
        ]
        self.assertEqual(inserted, [])

    def test_insert_failure_rolls_back_transaction(self):
        engine = FakeEngine(fail_on_energy=True)

        with self.assertRaisesRegex(RuntimeError, "Simulated insert failure"):
            execute_staging_import(self.report, engine=engine)

        self.assertTrue(engine.transaction.rolled_back)
        self.assertFalse(engine.transaction.committed)


if __name__ == "__main__":
    unittest.main()
