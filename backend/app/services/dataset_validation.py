"""Validation and non-mutating import-preview generation for energy data."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services.dataset_ingestion import IngestedDataset, SourceRecord, parse_date

TOLERANCE = Decimal("0.01")

NUMERIC_FIELDS = {
    "Import Rdg - Present",
    "Import Rdg - Previous",
    "Export Rdg - Present",
    "Export Rdg - Previous",
    "Meter Constant",
    "Import Units (kWh)",
    "Export Units (kWh)",
    "Net Consumption (kWh)",
    "Recorded MD",
    "Recorded Demand (kVA)",
    "Power Factor",
    "Solar Rdg - Present",
    "Solar Rdg - Previous",
    "Solar Generated (kWh)",
    "Fixed Charges (Rs)",
    "Energy Charges (Rs)",
    "PF Penalty / TCS Amt (Rs)",
    "MD Penalty (Rs)",
    "P&G Surcharge (Rs)",
    "Interest (Rs)",
    "FPPCA (Rs)",
    "True-up / Tariff Revision Arrears (Rs)",
    "Tax (Rs)",
    "Total Bill (Rs)",
    "Arrears (Rs)",
    "Credits & Adj. - IOD (Rs)",
    "Net Payable (Rs)",
    "Energy Rate (Rs/kWh)",
    "Fixed Rate (Rs/kVA)",
}
REQUIRED_VALUE_FIELDS = {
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
}
CONSUMPTION_FIELDS = {
    "Import Units (kWh)",
    "Export Units (kWh)",
    "Solar Generated (kWh)",
}
REGISTER_PAIRS = (
    ("import", "Import Rdg - Previous", "Import Rdg - Present", "Meter Constant", "Import Units (kWh)"),
    ("export", "Export Rdg - Previous", "Export Rdg - Present", "Meter Constant", "Export Units (kWh)"),
    ("solar", "Solar Rdg - Previous", "Solar Rdg - Present", None, "Solar Generated (kWh)"),
)
BILL_COMPONENT_FIELDS = (
    "Fixed Charges (Rs)",
    "Energy Charges (Rs)",
    "PF Penalty / TCS Amt (Rs)",
    "MD Penalty (Rs)",
    "P&G Surcharge (Rs)",
    "Interest (Rs)",
    "FPPCA (Rs)",
    "True-up / Tariff Revision Arrears (Rs)",
    "Tax (Rs)",
)
SUMMARY_METRICS = {
    "Import Units (kWh)": "import_kwh",
    "Export Units (kWh)": "export_kwh",
    "Net Consumption (kWh)": "net_kwh",
    "Solar Generated (kWh)": "solar_kwh",
}


@dataclass(slots=True)
class Finding:
    code: str
    severity: str
    message: str
    source_reference: str | None = None
    fields: list[str] = field(default_factory=list)
    values: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ValidatedRecord:
    source: SourceRecord
    period_start: date | None
    period_end: date | None
    evidence_status: str
    validation_status: str
    missing_fields: list[str]
    findings: list[Finding] = field(default_factory=list)
    exploratory_training_eligible: bool = False
    exploratory_training_status: str = "excluded"
    exploratory_training_reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ValidationReport:
    source_path: str
    source_sha256: str
    source_format: str
    source_sheet: str
    records: list[ValidatedRecord]
    findings: list[Finding]
    missing_fields: dict[str, list[str]]
    duplicate_records: list[dict[str, Any]]
    financial_discrepancies: list[Finding]
    meter_continuity_warnings: list[Finding]
    missing_months: list[str]
    missing_bill_periods: list[str]
    aggregates: dict[str, Any]
    source_metadata: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        record_rows = []
        for record in self.records:
            record_rows.append(
                {
                    "source_reference": record.source.source_reference,
                    "period_start": record.period_start,
                    "period_end": record.period_end,
                    "evidence_status": record.evidence_status,
                    "validation_status": record.validation_status,
                    "exploratory_training_eligible": record.exploratory_training_eligible,
                    "exploratory_training_status": record.exploratory_training_status,
                    "exploratory_training_reasons": record.exploratory_training_reasons,
                    "missing_fields": record.missing_fields,
                    "findings": [asdict(item) for item in record.findings],
                }
            )
        return {
            "source": {
                "path": self.source_path,
                "sha256": self.source_sha256,
                "format": self.source_format,
                "sheet": self.source_sheet,
                "solar_multiplier": self.source_metadata.get("solar_multiplier"),
                "formula_count": self.source_metadata.get("formula_count", 0),
                "uncached_formula_count": self.source_metadata.get(
                    "uncached_formula_count", 0
                ),
                "sheet_names": self.source_metadata.get("sheet_names", []),
            },
            "summary": {
                "total_records_examined": len(self.records),
                "valid_records": sum(row.validation_status == "valid" for row in self.records),
                "records_requiring_review": sum(
                    row.validation_status == "review" for row in self.records
                ),
                "rejected_records": sum(
                    row.validation_status == "rejected" for row in self.records
                ),
                "exploratory_training_candidates": sum(
                    row.exploratory_training_eligible for row in self.records
                ),
                "estimated_records": sum(
                    row.evidence_status == "estimated" for row in self.records
                ),
                "verified_actual_records": sum(
                    row.evidence_status == "verified_actual" for row in self.records
                ),
                "unverified_actual_records": sum(
                    row.evidence_status == "unverified_actual" for row in self.records
                ),
                "missing_evidence_records": sum(
                    row.evidence_status == "missing" for row in self.records
                ),
                "missing_field_counts": {
                    name: len(references) for name, references in self.missing_fields.items()
                },
                "duplicate_records": len(self.duplicate_records),
                "financial_discrepancies": len(self.financial_discrepancies),
                "meter_continuity_warnings": len(self.meter_continuity_warnings),
                "missing_months": self.missing_months,
                "missing_bill_periods": self.missing_bill_periods,
                "aggregates": self.aggregates,
                "database_insertions_performed": 0,
            },
            "findings": [asdict(item) for item in self.findings],
            "records": record_rows,
            "duplicates": self.duplicate_records,
            "financial_discrepancies": [
                asdict(item) for item in self.financial_discrepancies
            ],
            "meter_continuity_warnings": [
                asdict(item) for item in self.meter_continuity_warnings
            ],
            "missing_fields": self.missing_fields,
        }


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _decimal(value: Any) -> Decimal:
    if isinstance(value, bool):
        raise ValueError("Boolean is not a numeric value")
    if isinstance(value, Decimal):
        number = value
    elif isinstance(value, (int, float)):
        number = Decimal(str(value))
    elif isinstance(value, str):
        number = Decimal(value.strip().replace(",", ""))
    else:
        raise ValueError(f"Expected a numeric value, got {type(value).__name__}")
    if not number.is_finite():
        raise ValueError("Numeric value must be finite")
    return number


def _json_number(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")


def _month_name(start: date) -> str:
    return start.strftime("%Y-%m")


def _month_sequence(start: date, end: date) -> list[str]:
    result: list[str] = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        result.append(f"{year:04d}-{month:02d}")
        year += month // 12
        month = month % 12 + 1
    return result


def validate_dataset(dataset: IngestedDataset) -> ValidationReport:
    validated: list[ValidatedRecord] = []
    all_findings: list[Finding] = []
    missing_fields: dict[str, list[str]] = defaultdict(list)

    for source in dataset.records:
        findings: list[Finding] = []
        missing: list[str] = []
        parsed: dict[str, Decimal | None] = {}

        def add(
            code: str,
            severity: str,
            message: str,
            fields: list[str] | None = None,
            values: dict[str, Any] | None = None,
        ) -> None:
            findings.append(
                Finding(
                    code=code,
                    severity=severity,
                    message=message,
                    source_reference=source.source_reference,
                    fields=fields or [],
                    values=values or {},
                )
            )

        for field_name in dataset.metadata["headers"]:
            value = source.value(field_name)
            if _is_blank(value):
                missing.append(field_name)
                missing_fields[field_name].append(source.source_reference)

        dates: dict[str, date | None] = {}
        for field_name in ("Billing From", "Billing To (Reading Date)"):
            raw = source.value(field_name)
            if _is_blank(raw):
                dates[field_name] = None
                add("missing_required_value", "error", f"Required field {field_name} is blank.", [field_name])
                continue
            try:
                dates[field_name] = parse_date(raw)
            except ValueError:
                dates[field_name] = None
                add(
                    "invalid_date",
                    "error",
                    f"Field {field_name} is not a supported date value.",
                    [field_name],
                    {"value": str(raw)},
                )

        for field_name in REQUIRED_VALUE_FIELDS - {"Billing From", "Billing To (Reading Date)"}:
            raw = source.value(field_name)
            if field_name == "Month":
                if _is_blank(raw):
                    add("missing_required_value", "error", "Required field Month is blank.", [field_name])
                elif not isinstance(raw, (str, date)):
                    add(
                        "invalid_month_label",
                        "error",
                        "Month must be a text label or date value.",
                        [field_name],
                        {"value": str(raw)},
                    )
                continue
            if _is_blank(raw):
                add("missing_required_value", "error", f"Required field {field_name} is blank.", [field_name])
                parsed[field_name] = None
                continue
            try:
                parsed[field_name] = _decimal(raw)
            except (ValueError, InvalidOperation):
                parsed[field_name] = None
                add(
                    "invalid_numeric_value",
                    "error",
                    f"Field {field_name} is not a finite numeric value.",
                    [field_name],
                    {"value": str(raw)},
                )

        for field_name in NUMERIC_FIELDS - set(parsed):
            raw = source.value(field_name)
            if _is_blank(raw):
                parsed[field_name] = None
                continue
            try:
                parsed[field_name] = _decimal(raw)
            except (ValueError, InvalidOperation):
                parsed[field_name] = None
                add(
                    "invalid_numeric_value",
                    "error",
                    f"Field {field_name} is not a finite numeric value.",
                    [field_name],
                    {"value": str(raw)},
                )

        start = dates.get("Billing From")
        end = dates.get("Billing To (Reading Date)")
        if start is not None and end is not None and end <= start:
            add(
                "invalid_billing_period",
                "error",
                "Billing period end must be after its start.",
                ["Billing From", "Billing To (Reading Date)"],
                {"start": start.isoformat(), "end": end.isoformat()},
            )

        month_label = source.value("Month")
        if start is not None and isinstance(month_label, str):
            expected_labels = {start.strftime("%b %Y"), start.strftime("%B %Y")}
            if month_label.strip() not in expected_labels:
                add(
                    "month_label_mismatch",
                    "warning",
                    "Month label does not match the billing-period start date.",
                    ["Month", "Billing From"],
                    {"month_label": month_label, "period_start": start.isoformat()},
                )

        for field_name in (
            "Import Rdg - Previous",
            "Import Rdg - Present",
            "Export Rdg - Previous",
            "Export Rdg - Present",
            "Solar Rdg - Previous",
            "Solar Rdg - Present",
        ):
            value = parsed.get(field_name)
            if value is not None and value < 0:
                add(
                    "negative_register_reading",
                    "error",
                    "Cumulative register readings cannot be negative.",
                    [field_name],
                    {"value": _json_number(value)},
                )

        multiplier = parsed.get("Meter Constant")
        if multiplier is not None and multiplier <= 0:
            add(
                "invalid_meter_multiplier",
                "error",
                "Meter multiplier must be greater than zero.",
                ["Meter Constant"],
                {"value": _json_number(multiplier)},
            )

        for field_name in CONSUMPTION_FIELDS:
            value = parsed.get(field_name)
            if value is not None and value < 0:
                add(
                    "negative_consumption",
                    "error",
                    f"{field_name} cannot be negative.",
                    [field_name],
                    {"value": _json_number(value)},
                )

        net = parsed.get("Net Consumption (kWh)")
        if net is not None and net < 0:
            add(
                "negative_net_grid_consumption",
                "warning",
                "Net grid consumption is negative; this may represent net export and requires review.",
                ["Net Consumption (kWh)"],
                {"value": _json_number(net)},
            )

        for channel, previous_field, present_field, multiplier_field, consumption_field in REGISTER_PAIRS:
            previous = parsed.get(previous_field)
            present = parsed.get(present_field)
            if previous is None or present is None:
                if channel == "solar" and (previous is not None or present is not None):
                    add(
                        "incomplete_cumulative_reading",
                        "warning",
                        "Both previous and present solar register readings are required to calculate generation.",
                        [previous_field, present_field],
                    )
                continue
            if present < previous:
                add(
                    "cumulative_reading_decreased",
                    "error",
                    f"{channel.title()} present register reading is below its previous reading.",
                    [previous_field, present_field],
                    {
                        "previous": _json_number(previous),
                        "present": _json_number(present),
                    },
                )
                continue
            if multiplier_field is not None:
                channel_multiplier = parsed.get(multiplier_field)
            else:
                solar_multiplier = dataset.metadata.get("solar_multiplier")
                channel_multiplier = (
                    _decimal(solar_multiplier) if solar_multiplier is not None else None
                )
            if channel_multiplier is None:
                if previous != present:
                    add(
                        "missing_meter_multiplier",
                        "warning",
                        f"{channel.title()} register readings have no known multiplier.",
                        [previous_field, present_field],
                    )
                continue
            expected = (present - previous) * channel_multiplier
            observed = parsed.get(consumption_field)
            if observed is not None and abs(expected - observed) > TOLERANCE:
                add(
                    "consumption_calculation_mismatch",
                    "warning",
                    f"{channel.title()} calculated consumption differs from the register delta and multiplier.",
                    [previous_field, present_field, consumption_field],
                    {
                        "expected": _json_number(expected),
                        "observed": _json_number(observed),
                        "difference": _json_number(observed - expected),
                    },
                )

        import_units = parsed.get("Import Units (kWh)")
        export_units = parsed.get("Export Units (kWh)")
        if import_units is not None and export_units is not None and net is not None:
            expected_net = import_units - export_units
            if abs(expected_net - net) > TOLERANCE:
                add(
                    "net_consumption_mismatch",
                    "warning",
                    "Net consumption differs from import units minus export units.",
                    ["Import Units (kWh)", "Export Units (kWh)", "Net Consumption (kWh)"],
                    {
                        "expected": _json_number(expected_net),
                        "observed": _json_number(net),
                    },
                )

        notes = source.value("Notes")
        notes_text = str(notes or "").casefold()
        explicit_status = str(
            source.value("Verification Status") or source.value("Data Status") or ""
        ).strip().casefold()
        notes_indicate_estimate = any(
            token in notes_text for token in ("inferred", "estimated", "estimate")
        )
        verified_status = explicit_status in {
            "verified",
            "verified actual",
            "verified_actual",
        }
        if explicit_status in {"rejected", "invalid"}:
            evidence_status = "rejected"
        elif explicit_status in {"estimated", "estimate", "inferred"} or notes_indicate_estimate:
            evidence_status = "estimated"
            if verified_status:
                add(
                    "evidence_status_conflict",
                    "warning",
                    "The source marks this record verified but its notes identify estimated/inferred values; retain it as estimated pending review.",
                    ["Notes", "Verification Status"],
                )
        elif verified_status:
            evidence_status = "verified_actual"
        elif explicit_status in {"unverified", "unverified actual", "needs_review"}:
            evidence_status = "unverified_actual"
        elif explicit_status in {"missing", "unavailable", "not available"}:
            evidence_status = "missing"
        elif parsed.get("Total Bill (Rs)") is not None:
            evidence_status = "unverified_actual"
        elif any(parsed.get(field_name) is not None for field_name in (
            "Import Rdg - Present",
            "Export Rdg - Present",
            "Import Units (kWh)",
            "Export Units (kWh)",
        )):
            evidence_status = "estimated" if "bill not provided" in notes_text else "missing"
        else:
            evidence_status = "missing"

        total_bill = parsed.get("Total Bill (Rs)")
        if total_bill is None:
            if evidence_status == "estimated":
                add(
                    "bill_not_provided_estimates_only",
                    "warning",
                    "The record has inferred/estimated readings but no source bill amount.",
                    ["Total Bill (Rs)", "Net Payable (Rs)"],
                )
            elif any(parsed.get(field_name) is not None for field_name in CONSUMPTION_FIELDS):
                add(
                    "bill_amount_missing",
                    "warning",
                    "Consumption is present but no bill total is available.",
                    ["Total Bill (Rs)"],
                )
        else:
            component_values = [parsed.get(name) for name in BILL_COMPONENT_FIELDS]
            if any(value is not None for value in component_values):
                component_sum = sum(
                    (value for value in component_values if value is not None),
                    Decimal(0),
                )
                difference = component_sum - total_bill
                if abs(difference) > TOLERANCE:
                    finding = Finding(
                        "bill_component_total_mismatch",
                        "warning",
                        "Bill component sum differs from the printed total bill.",
                        source.source_reference,
                        [*BILL_COMPONENT_FIELDS, "Total Bill (Rs)"],
                        {
                            "component_sum": _json_number(component_sum),
                            "printed_total": _json_number(total_bill),
                            "difference": _json_number(difference),
                        },
                    )
                    findings.append(finding)
            arrears = parsed.get("Arrears (Rs)") or Decimal(0)
            credits = parsed.get("Credits & Adj. - IOD (Rs)") or Decimal(0)
            payable = parsed.get("Net Payable (Rs)")
            if payable is not None:
                difference = total_bill + arrears + credits - payable
                if abs(difference) > TOLERANCE:
                    findings.append(
                        Finding(
                            "net_payable_mismatch",
                            "warning",
                            "Printed total plus arrears and credits differs from net payable.",
                            source.source_reference,
                            ["Total Bill (Rs)", "Arrears (Rs)", "Credits & Adj. - IOD (Rs)", "Net Payable (Rs)"],
                            {
                                "calculated_payable": _json_number(total_bill + arrears + credits),
                                "printed_payable": _json_number(payable),
                                "difference": _json_number(difference),
                            },
                        )
                    )

        if explicit_status in {"rejected", "invalid"}:
            validation_status = "rejected"
        elif any(item.severity == "error" for item in findings):
            validation_status = "rejected"
        elif findings or evidence_status in {"estimated", "missing"}:
            validation_status = "review"
        else:
            validation_status = "valid"
        validated.append(
            ValidatedRecord(
                source=source,
                period_start=start,
                period_end=end,
                evidence_status=evidence_status,
                validation_status=validation_status,
                missing_fields=missing,
                findings=findings,
            )
        )

    duplicates: list[dict[str, Any]] = []
    by_period: dict[tuple[date, date], list[ValidatedRecord]] = defaultdict(list)
    for item in validated:
        if item.period_start is not None and item.period_end is not None:
            by_period[(item.period_start, item.period_end)].append(item)
    for (period_start, period_end), period_records in by_period.items():
        if len(period_records) > 1:
            for duplicate in period_records[1:]:
                duplicates.append(
                    {
                        "period_start": period_start,
                        "period_end": period_end,
                        "source_reference": duplicate.source.source_reference,
                    }
                )
            for item in period_records:
                item.findings.append(
                    Finding(
                        "duplicate_billing_period",
                        "warning",
                        "More than one source record has the same billing period.",
                        item.source.source_reference,
                        ["Billing From", "Billing To (Reading Date)"],
                    )
                )
                if item.validation_status == "valid":
                    item.validation_status = "review"

    sorted_periods = sorted(
        (item for item in validated if item.period_start and item.period_end),
        key=lambda item: (item.period_start, item.period_end),
    )
    overlap_flagged: set[str] = set()
    for index, previous in enumerate(sorted_periods):
        assert previous.period_end is not None
        for current in sorted_periods[index + 1 :]:
            assert current.period_start is not None and current.period_end is not None
            if current.period_start >= previous.period_end:
                break
            for record, other in ((previous, current), (current, previous)):
                if record.source.source_reference in overlap_flagged:
                    continue
                finding = Finding(
                    "overlapping_billing_periods",
                    "warning",
                    "Billing period overlaps another source record; verify date boundary convention.",
                    record.source.source_reference,
                    ["Billing From", "Billing To (Reading Date)"],
                    {
                        "overlapping_period_start": other.period_start.isoformat(),
                        "overlapping_period_end": other.period_end.isoformat(),
                    },
                )
                record.findings.append(finding)
                overlap_flagged.add(record.source.source_reference)
                if record.validation_status == "valid":
                    record.validation_status = "review"

    continuity_warnings = _check_reading_continuity(sorted_periods)
    for finding in continuity_warnings:
        matching = next(
            (item for item in validated if item.source.source_reference == finding.source_reference),
            None,
        )
        if matching is not None:
            matching.findings.append(finding)
            if matching.validation_status == "valid":
                matching.validation_status = "review"

    for record in validated:
        _assess_exploratory_training_eligibility(record)

    month_starts = sorted(
        (item.period_start for item in validated if item.period_start is not None)
    )
    expected_months = (
        _month_sequence(month_starts[0], month_starts[-1]) if month_starts else []
    )
    found_months = {_month_name(month) for month in month_starts}
    missing_months = [month for month in expected_months if month not in found_months]
    missing_bill_periods = [
        _month_name(item.period_start)
        for item in validated
        if item.period_start is not None and item.source.value("Total Bill (Rs)") in (None, "")
    ]

    financial_discrepancies = [
        finding
        for record in validated
        for finding in record.findings
        if finding.code in {"bill_component_total_mismatch", "net_payable_mismatch"}
    ]
    all_findings.extend(finding for record in validated for finding in record.findings)
    global_findings = _summary_estimate_findings(dataset, validated)
    all_findings.extend(global_findings)

    aggregate_values = _aggregate_records(validated)
    aggregate_values["solar_multiplier"] = dataset.metadata.get("solar_multiplier")
    return ValidationReport(
        source_path=str(dataset.source_path),
        source_sha256=str(dataset.metadata["workbook_sha256"]),
        source_format=str(dataset.metadata["format"]),
        source_sheet=str(dataset.metadata["sheet_name"]),
        records=validated,
        findings=all_findings,
        missing_fields=dict(missing_fields),
        duplicate_records=duplicates,
        financial_discrepancies=financial_discrepancies,
        meter_continuity_warnings=continuity_warnings,
        missing_months=missing_months,
        missing_bill_periods=missing_bill_periods,
        aggregates=aggregate_values,
        source_metadata=dataset.metadata,
    )


def _field_decimal(record: SourceRecord, field_name: str) -> Decimal | None:
    value = record.value(field_name)
    if _is_blank(value):
        return None
    try:
        return _decimal(value)
    except (ValueError, InvalidOperation):
        return None


def _assess_exploratory_training_eligibility(record: ValidatedRecord) -> None:
    reasons: list[str] = []
    seen_reasons: set[tuple[str, tuple[str, ...]]] = set()
    blocked = False

    def add_reason(
        code: str,
        message: str,
        fields: list[str] | None = None,
        *,
        blocking: bool = True,
    ) -> None:
        nonlocal blocked
        key = (code, tuple(fields or ()))
        if key not in seen_reasons:
            reasons.append(f"{code}: {message}")
            seen_reasons.add(key)
        if blocking:
            blocked = True

    if record.evidence_status != "unverified_actual":
        add_reason(
            "evidence_not_unverified_actual",
            "Exploratory candidates must remain unverified actual records.",
        )
    if record.validation_status == "rejected":
        add_reason(
            "validation_rejected",
            "Rejected validation records are not exploratory candidates.",
        )

    if record.period_start is None or record.period_end is None:
        add_reason(
            "invalid_billing_dates",
            "Both billing dates must be present and valid.",
            ["Billing From", "Billing To (Reading Date)"],
        )
    elif record.period_end <= record.period_start:
        add_reason(
            "invalid_billing_period",
            "Billing period end must be after its start.",
            ["Billing From", "Billing To (Reading Date)"],
        )
    else:
        start = record.period_start
        expected_end = (
            date(start.year + 1, 1, 1)
            if start.month == 12
            else date(start.year, start.month + 1, 1)
        )
        if start.day != 1 or record.period_end != expected_end:
            add_reason(
                "invalid_monthly_period",
                "Billing dates must cover exactly one calendar month.",
                ["Billing From", "Billing To (Reading Date)"],
            )

    required_month_label = record.source.value("Month")
    if _is_blank(required_month_label):
        add_reason("missing_required_value", "Required field Month is blank.", ["Month"])
    elif any(
        finding.code in {"invalid_month_label", "month_label_mismatch"}
        for finding in record.findings
    ):
        for finding in record.findings:
            if finding.code in {"invalid_month_label", "month_label_mismatch"}:
                add_reason(finding.code, finding.message, finding.fields)

    required_numeric_fields = (
        "Import Rdg - Present",
        "Import Rdg - Previous",
        "Export Rdg - Present",
        "Export Rdg - Previous",
        "Meter Constant",
        "Import Units (kWh)",
        "Export Units (kWh)",
        "Net Consumption (kWh)",
    )
    for field_name in required_numeric_fields:
        if _field_decimal(record.source, field_name) is None:
            add_reason(
                "required_numeric_value_missing_or_invalid",
                f"{field_name} must be present and numeric.",
                [field_name],
            )

    if record.evidence_status in {"estimated", "missing", "rejected"}:
        add_reason(
            f"evidence_{record.evidence_status}",
            f"Records with {record.evidence_status} evidence are not exploratory candidates.",
        )

    # Existing findings are authoritative for register calculations, reconciliation,
    # duplicate/overlapping periods, and continuity; filter to consumption inputs.
    required_fields = set(required_numeric_fields)
    import_export_readings = {
        "Import Rdg - Present",
        "Import Rdg - Previous",
        "Export Rdg - Present",
        "Export Rdg - Previous",
    }
    relevant_findings = {
        "invalid_date",
        "invalid_billing_period",
        "duplicate_billing_period",
        "overlapping_billing_periods",
        "meter_reading_continuity_mismatch",
        "net_consumption_mismatch",
        "invalid_meter_multiplier",
        "missing_meter_multiplier",
        "consumption_calculation_mismatch",
    }
    for finding in record.findings:
        relevant = False
        if finding.code in relevant_findings:
            relevant = finding.code in {
                "invalid_date",
                "invalid_billing_period",
                "duplicate_billing_period",
                "overlapping_billing_periods",
                "meter_reading_continuity_mismatch",
                "net_consumption_mismatch",
                "invalid_meter_multiplier",
            } or bool(required_fields.intersection(finding.fields))
        elif finding.code == "missing_required_value":
            relevant = bool(required_fields.intersection(finding.fields)) or "Month" in finding.fields
        elif finding.code == "invalid_numeric_value":
            relevant = bool(required_fields.intersection(finding.fields))
        elif finding.code == "negative_register_reading":
            relevant = bool(import_export_readings.intersection(finding.fields))
        elif finding.code == "cumulative_reading_decreased":
            relevant = bool(import_export_readings.intersection(finding.fields))
        elif finding.code in {
            "negative_consumption",
            "negative_net_grid_consumption",
            "invalid_month_label",
            "month_label_mismatch",
        }:
            relevant = (
                finding.code in {"invalid_month_label", "month_label_mismatch"}
                or bool(required_fields.intersection(finding.fields))
            )
        if relevant:
            add_reason(finding.code, finding.message, finding.fields)

    for field_name in (
        "Import Units (kWh)",
        "Export Units (kWh)",
        "Net Consumption (kWh)",
        "Solar Generated (kWh)",
    ):
        value = _field_decimal(record.source, field_name)
        if value is not None and value < 0:
            add_reason(
                "negative_consumption",
                f"{field_name} cannot be negative.",
                [field_name],
            )

    multiplier = _field_decimal(record.source, "Meter Constant")
    if multiplier is not None and multiplier <= 0:
        add_reason(
            "invalid_meter_multiplier",
            "Meter multiplier must be greater than zero.",
            ["Meter Constant"],
        )

    for finding in record.findings:
        if finding.code in {"bill_component_total_mismatch", "net_payable_mismatch"}:
            add_reason(
                finding.code, finding.message, finding.fields, blocking=False
            )

    record.exploratory_training_eligible = not blocked
    if record.exploratory_training_eligible:
        add_reason(
            "eligible_actual_record",
            "Unverified actual consumption passes the exploratory eligibility checks.",
            blocking=False,
        )
        record.exploratory_training_status = "eligible"
    else:
        record.exploratory_training_status = "excluded"
    record.exploratory_training_reasons = reasons


def _database_verification_status(record: ValidatedRecord) -> str:
    if record.evidence_status == "rejected" or record.validation_status == "rejected":
        return "rejected"
    if (
        record.evidence_status == "verified_actual"
        and record.validation_status == "valid"
    ):
        return "verified"
    return "needs_review"


def _check_reading_continuity(records: list[ValidatedRecord]) -> list[Finding]:
    warnings: list[Finding] = []
    pairs = (
        ("import", "Import Rdg - Present", "Import Rdg - Previous"),
        ("export", "Export Rdg - Present", "Export Rdg - Previous"),
        ("solar", "Solar Rdg - Present", "Solar Rdg - Previous"),
    )
    for previous, current in zip(records, records[1:]):
        if previous.period_end is None or current.period_start != previous.period_end:
            continue
        for channel, present_field, next_previous_field in pairs:
            present = _field_decimal(previous.source, present_field)
            next_previous = _field_decimal(current.source, next_previous_field)
            if present is None or next_previous is None:
                continue
            difference = next_previous - present
            if abs(difference) > TOLERANCE:
                warnings.append(
                    Finding(
                        "meter_reading_continuity_mismatch",
                        "warning",
                        f"{channel.title()} register does not carry forward to the next period.",
                        current.source.source_reference,
                        [present_field, next_previous_field],
                        {
                            "previous_present": _json_number(present),
                            "next_previous": _json_number(next_previous),
                            "difference": _json_number(difference),
                        },
                    )
                )
    return warnings


def _summary_estimate_findings(
    dataset: IngestedDataset, records: list[ValidatedRecord]
) -> list[Finding]:
    summary = dataset.metadata.get("summary")
    if not summary or not summary.get("annual_totals"):
        return []
    findings: list[Finding] = []
    estimates_by_year: dict[int, list[ValidatedRecord]] = defaultdict(list)
    for record in records:
        if record.evidence_status == "estimated" and record.period_start is not None:
            estimates_by_year[record.period_start.year].append(record)
    for year, estimated_records in estimates_by_year.items():
        annual = summary["annual_totals"].get(year)
        if not annual:
            continue
        for field_name, metric_name in SUMMARY_METRICS.items():
            published = annual.get(metric_name)
            if published is None:
                continue
            all_values = [
                _field_decimal(item.source, field_name)
                for item in records
                if item.period_start is not None and item.period_start.year == year
            ]
            actual_values = [
                _field_decimal(item.source, field_name)
                for item in records
                if item.period_start is not None
                and item.period_start.year == year
                and item.evidence_status not in {"estimated", "missing", "rejected"}
            ]
            if any(value is None for value in all_values):
                continue
            all_sum = sum((value for value in all_values if value is not None), Decimal(0))
            actual_sum = sum((value for value in actual_values if value is not None), Decimal(0))
            try:
                published_value = _decimal(published)
            except (ValueError, InvalidOperation):
                continue
            if (
                abs(published_value - all_sum) <= TOLERANCE
                and abs(published_value - actual_sum) > TOLERANCE
            ):
                findings.append(
                    Finding(
                        "estimated_values_in_source_summary_totals",
                        "warning",
                        "The source annual summary includes estimated values; keep these out of verified-actual aggregates.",
                        None,
                        [field_name],
                        {
                            "year": year,
                            "summary_value": _json_number(published_value),
                            "all_periods_sum": _json_number(all_sum),
                            "non_estimated_sum": _json_number(actual_sum),
                            "estimated_source_references": [
                                record.source.source_reference for record in estimated_records
                            ],
                        },
                    )
                )
    averages = summary.get("averages")
    if averages:
        for field_name, metric_name in SUMMARY_METRICS.items():
            published = averages.get(metric_name)
            if published is None:
                continue
            all_values = [
                _field_decimal(item.source, field_name)
                for item in records
                if item.period_start is not None
            ]
            actual_values = [
                _field_decimal(item.source, field_name)
                for item in records
                if item.period_start is not None
                and item.evidence_status not in {"estimated", "missing", "rejected"}
            ]
            if not all_values or any(value is None for value in all_values):
                continue
            try:
                published_value = _decimal(published)
            except (ValueError, InvalidOperation):
                continue
            all_sum = sum(
                (value for value in all_values if value is not None), Decimal(0)
            )
            actual_known = [value for value in actual_values if value is not None]
            actual_sum = sum(actual_known, Decimal(0))
            billed_period_count = sum(
                _field_decimal(item.source, "Total Bill (Rs)") is not None
                for item in records
                if item.period_start is not None
            )
            all_denominators = {
                denominator
                for denominator in (len(all_values), billed_period_count, len(actual_known))
                if denominator > 0
            }
            actual_denominators = {
                denominator
                for denominator in (len(actual_known), billed_period_count)
                if denominator > 0
            }
            all_averages = {
                denominator: all_sum / denominator
                for denominator in all_denominators
            }
            actual_averages = {
                denominator: actual_sum / denominator
                for denominator in actual_denominators
            }
            rounding_tolerance = max(
                TOLERANCE, abs(published_value) * Decimal("0.005")
            )
            matched_all_denominators = [
                denominator
                for denominator, average in all_averages.items()
                if abs(published_value - average) <= rounding_tolerance
            ]
            matched_actual_denominators = [
                denominator
                for denominator, average in actual_averages.items()
                if abs(published_value - average) <= rounding_tolerance
            ]
            if matched_all_denominators and not matched_actual_denominators:
                findings.append(
                    Finding(
                        "estimated_values_in_source_summary_average",
                        "warning",
                        "The source average is consistent with all monthly values, including estimates; verify that estimated periods are excluded from actual averages.",
                        None,
                        [field_name],
                        {
                            "summary_average": _json_number(published_value),
                            "all_periods_sum": _json_number(all_sum),
                            "non_estimated_sum": _json_number(actual_sum),
                            "matching_all_period_denominators": matched_all_denominators,
                            "matching_non_estimated_denominators": matched_actual_denominators,
                            "estimated_source_references": [
                                record.source.source_reference
                                for record in records
                                if record.evidence_status == "estimated"
                            ],
                        },
                    )
                )
    return findings


def _aggregate_records(records: list[ValidatedRecord]) -> dict[str, Any]:
    groups: dict[str, list[ValidatedRecord]] = defaultdict(list)
    for record in records:
        groups[record.evidence_status].append(record)
    result: dict[str, Any] = {}
    for status in ("verified_actual", "unverified_actual", "estimated"):
        members = groups.get(status, [])
        if status == "verified_actual":
            members = [
                record for record in members if record.validation_status == "valid"
            ]
        totals: dict[str, Decimal] = {}
        for field_name, output_name in (
            ("Import Units (kWh)", "import_kwh"),
            ("Export Units (kWh)", "export_kwh"),
            ("Net Consumption (kWh)", "net_kwh"),
            ("Solar Generated (kWh)", "solar_kwh"),
            ("Total Bill (Rs)", "total_bill_rs"),
            ("Net Payable (Rs)", "net_payable_rs"),
        ):
            values = [_field_decimal(record.source, field_name) for record in members]
            known = [value for value in values if value is not None]
            if known:
                totals[output_name] = sum(known, Decimal(0))
        result[status] = {
            "record_count": len(members),
            "totals": {key: _json_number(value) for key, value in totals.items()},
        }
    result["exploratory_training_candidates"] = sum(
        record.exploratory_training_eligible for record in records
    )
    result["model_training_records"] = 0
    return result


def build_import_preview(report: ValidationReport) -> list[dict[str, Any]]:
    """Build candidates only; this function has no database write path."""
    preview: list[dict[str, Any]] = []
    for record in report.records:
        source = record.source
        period_start = record.period_start.isoformat() if record.period_start else None
        period_end = record.period_end.isoformat() if record.period_end else None
        status_blocker = (
            "Source record is not explicitly verified against the original bill."
            if record.evidence_status != "verified_actual"
            else None
        )
        if record.evidence_status != "estimated":
            for channel, previous_field, present_field, multiplier_field, consumption_field in REGISTER_PAIRS:
                previous = _field_decimal(source, previous_field)
                present = _field_decimal(source, present_field)
                if previous is None or present is None:
                    continue
                multiplier = (
                    _field_decimal(source, multiplier_field)
                    if multiplier_field
                    else (
                        _decimal(report.aggregates.get("solar_multiplier"))
                        if report.aggregates.get("solar_multiplier") is not None
                        else None
                    )
                )
                consumption = _field_decimal(source, consumption_field)
                blockers = [
                    item
                    for item in (
                        status_blocker,
                        "Meter identity and database meter_id are not established by the workbook.",
                        "The register's physical measurement unit is not explicitly stated.",
                    )
                    if item is not None
                ]
                if record.validation_status != "valid":
                    blockers.append("Record has validation findings requiring review.")
                payload = {
                    "meter_id": None,
                    "reading_at": period_end,
                    "reading_type": "cumulative_register",
                    "previous_reading": _json_number(previous),
                    "present_reading": _json_number(present),
                    "multiplier": _json_number(multiplier),
                    "calculated_consumption": _json_number(consumption),
                    "measurement_unit": None,
                    "source_type": "workbook",
                    "source_reference": source.source_reference,
                    "verification_status": _database_verification_status(record),
                }
                preview.append(
                    {
                        "record_type": "energy_readings",
                        "period_start": period_start,
                        "period_end": period_end,
                        "channel": channel,
                        "evidence_status": record.evidence_status,
                        "eligible_for_database": not blockers,
                        "blockers": blockers,
                        "payload": payload,
                    }
                )

        if _field_decimal(source, "Total Bill (Rs)") is not None:
            reported_total_units = _field_decimal(source, "Total Units (kWh)")
            estimated_total_units = _field_decimal(
                source, "Estimated Total Units (kWh)"
            )
            if (
                record.evidence_status == "estimated"
                and estimated_total_units is None
            ):
                estimated_total_units = reported_total_units
            blockers = [
                "Bill-to-meter/account relationship is not established.",
                "Workbook transcription has not been verified against the original bill.",
            ]
            if record.validation_status != "valid":
                blockers.append("Record has validation findings requiring review.")
            preview.append(
                {
                    "record_type": "monthly_bills",
                    "period_start": period_start,
                    "period_end": period_end,
                    "channel": None,
                    "evidence_status": record.evidence_status,
                    "eligible_for_database": False,
                    "blockers": blockers,
                    "payload": {
                        "meter_id": None,
                        "billing_period_start": period_start,
                        "billing_period_end": period_end,
                        "bill_date": None,
                        "total_units_actual": (
                            _json_number(_field_decimal(source, "Total Units (kWh)"))
                            if record.evidence_status
                            in {"verified_actual", "unverified_actual"}
                            else None
                        ),
                        "total_units_estimated": _json_number(
                            estimated_total_units
                        ),
                        "payable_amount_actual": (
                            _json_number(_field_decimal(source, "Net Payable (Rs)"))
                            if record.evidence_status
                            in {"verified_actual", "unverified_actual"}
                            else None
                        ),
                        "payable_amount_estimated": (
                            _json_number(_field_decimal(source, "Net Payable (Rs)"))
                            if record.evidence_status == "estimated"
                            else None
                        ),
                        "tariff_code": source.value("Tariff Code"),
                        "source_unit_values": {
                            "import_kwh": _json_number(
                                _field_decimal(source, "Import Units (kWh)")
                            ),
                            "export_kwh": _json_number(
                                _field_decimal(source, "Export Units (kWh)")
                            ),
                            "net_kwh": _json_number(
                                _field_decimal(source, "Net Consumption (kWh)")
                            ),
                        },
                        "currency_code": None,
                        "source_type": "workbook",
                        "source_reference": source.source_reference,
                        "verification_status": _database_verification_status(record),
                    },
                }
            )
            line_number = 1
            for component_field, component_type in _LINE_ITEM_TYPES.items():
                amount = _field_decimal(source, component_field)
                if amount is None:
                    continue
                preview.append(
                    {
                        "record_type": "bill_line_items",
                        "period_start": period_start,
                        "period_end": period_end,
                        "channel": None,
                        "evidence_status": record.evidence_status,
                        "eligible_for_database": False,
                        "blockers": [
                            "Parent monthly bill is not eligible and has no database ID.",
                            "Original bill-line wording has not been verified against the source invoice.",
                        ],
                        "payload": {
                            "monthly_bill_id": None,
                            "tariff_rule_id": None,
                            "line_number": line_number,
                            "component_type": component_type,
                            "component_description": component_field,
                            "original_amount": _json_number(amount),
                            "currency_code": None,
                            "source_reference": source.source_reference,
                            "verification_status": _database_verification_status(record),
                        },
                    }
                )
                line_number += 1

            for total_field in ("Total Bill (Rs)", "Net Payable (Rs)"):
                amount = _field_decimal(source, total_field)
                if amount is None:
                    continue
                preview.append(
                    {
                        "record_type": "bill_line_items",
                        "period_start": period_start,
                        "period_end": period_end,
                        "channel": None,
                        "evidence_status": record.evidence_status,
                        "eligible_for_database": False,
                        "blockers": [
                            "Parent monthly bill is not eligible and has no database ID.",
                            "Original bill-line wording has not been verified against the source invoice.",
                        ],
                        "payload": {
                            "monthly_bill_id": None,
                            "tariff_rule_id": None,
                            "line_number": line_number,
                            "component_type": "total_payable",
                            "component_description": total_field,
                            "original_amount": _json_number(amount),
                            "currency_code": None,
                            "source_reference": source.source_reference,
                            "verification_status": "needs_review",
                        },
                    }
                )
                line_number += 1

        if record.evidence_status == "estimated":
            preview.append(
                {
                    "record_type": "estimated_comparison_only",
                    "period_start": period_start,
                    "period_end": period_end,
                    "channel": None,
                    "evidence_status": "estimated",
                    "eligible_for_database": False,
                    "blockers": [
                        "No bill was provided for this period.",
                        "The existing energy_readings schema has no explicit estimated-value field.",
                        "Retain only for separate validation/comparison until schema and meter mapping are approved.",
                    ],
                    "payload": {
                        "source_reference": source.source_reference,
                        "import_kwh_estimated": _json_number(
                            _field_decimal(source, "Import Units (kWh)")
                        ),
                        "export_kwh_estimated": _json_number(
                            _field_decimal(source, "Export Units (kWh)")
                        ),
                        "net_kwh_estimated": _json_number(
                            _field_decimal(source, "Net Consumption (kWh)")
                        ),
                    },
                }
            )
    return preview


_LINE_ITEM_TYPES = {
    "Fixed Charges (Rs)": "fixed_charge",
    "Energy Charges (Rs)": "energy_charge",
    "PF Penalty / TCS Amt (Rs)": "other",
    "MD Penalty (Rs)": "other",
    "P&G Surcharge (Rs)": "surcharge",
    "Interest (Rs)": "surcharge",
    "FPPCA (Rs)": "surcharge",
    "True-up / Tariff Revision Arrears (Rs)": "adjustment",
    "Tax (Rs)": "tax",
    "Arrears (Rs)": "adjustment",
    "Credits & Adj. - IOD (Rs)": "adjustment",
}

