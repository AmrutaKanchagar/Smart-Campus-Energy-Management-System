"""Read-only energy and bill calculations over validated source records."""

from __future__ import annotations

import math
from dataclasses import asdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any

from app.services.dataset_ingestion import SourceRecord
from app.services.dataset_validation import (
    BILL_COMPONENT_FIELDS,
    TOLERANCE,
    Finding,
    ValidationReport,
    ValidatedRecord,
    _decimal,
    _field_decimal,
    _is_blank,
)

KWH_OUTPUT_QUANTUM = Decimal("0.000001")
MONEY_OUTPUT_QUANTUM = Decimal("0.01")

IMPORT_READINGS = ("Import Rdg - Previous", "Import Rdg - Present")
EXPORT_READINGS = ("Export Rdg - Previous", "Export Rdg - Present")
SOLAR_READINGS = ("Solar Rdg - Previous", "Solar Rdg - Present")
RECORDED_CONSUMPTION = {
    "import": "Import Units (kWh)",
    "export": "Export Units (kWh)",
    "net": "Net Consumption (kWh)",
}
BILL_RECONCILIATION_FIELDS = (
    "Total Bill (Rs)",
    "Arrears (Rs)",
    "Credits & Adj. - IOD (Rs)",
    "Net Payable (Rs)",
)


def _json_source_value(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value


def _calculated_number(
    value: Decimal | None, *, money: bool = False
) -> float | None:
    if value is None:
        return None
    quantum = MONEY_OUTPUT_QUANTUM if money else KWH_OUTPUT_QUANTUM
    return float(value.quantize(quantum, rounding=ROUND_HALF_UP))


def _source_cell(record: SourceRecord, field_name: str) -> dict[str, Any]:
    if field_name in record.formulas:
        value = record.calculated_values.get(field_name)
        status = (
            "formula_result_unavailable"
            if _is_blank(value)
            else "formula_result_available"
        )
        return {
            "value": _json_source_value(value),
            "formula": record.formulas[field_name],
            "status": status,
        }
    if field_name not in record.raw_values:
        return {"value": None, "formula": None, "status": "not_in_source"}
    value = record.raw_values[field_name]
    return {
        "value": _json_source_value(value),
        "formula": None,
        "status": "blank" if _is_blank(value) else "provided",
    }


def _unavailable_reason(record: SourceRecord, field_name: str) -> tuple[str, str]:
    cell = _source_cell(record, field_name)
    if cell["status"] == "formula_result_unavailable":
        return (
            "formula_result_unavailable",
            f"{field_name} is a formula with no cached result.",
        )
    if cell["status"] == "not_in_source":
        return "not_in_source", f"{field_name} is not present in the source."
    if cell["status"] == "blank":
        return "blank_source_value", f"{field_name} is blank in the source."
    return "invalid_numeric_value", f"{field_name} is not a valid finite number."


def _add_unavailable(
    unavailable_fields: list[dict[str, str]],
    seen: set[tuple[str, str]],
    field_name: str,
    reason: str,
    message: str,
) -> None:
    key = (field_name, reason)
    if key not in seen:
        unavailable_fields.append(
            {"field": field_name, "reason": reason, "message": message}
        )
        seen.add(key)


def _read_decimal(
    record: SourceRecord,
    field_name: str,
    unavailable_fields: list[dict[str, str]],
    seen_unavailable: set[tuple[str, str]],
) -> Decimal | None:
    value = _field_decimal(record, field_name)
    if value is None:
        reason, message = _unavailable_reason(record, field_name)
        _add_unavailable(
            unavailable_fields, seen_unavailable, field_name, reason, message
        )
    return value


def _has_source_field(record: SourceRecord, field_name: str) -> bool:
    return field_name in record.raw_values or field_name in record.formulas


def _multiplier(
    record: SourceRecord,
    channel: str,
    source_metadata: dict[str, Any],
    unavailable_fields: list[dict[str, str]],
    seen_unavailable: set[tuple[str, str]],
) -> tuple[str, dict[str, Any], Decimal | None]:
    if channel in {"import", "export"}:
        dedicated_field = f"{channel.title()} Meter Constant"
        field_name = (
            dedicated_field
            if _has_source_field(record, dedicated_field)
            else "Meter Constant"
        )
        cell = _source_cell(record, field_name)
        value = _read_decimal(
            record, field_name, unavailable_fields, seen_unavailable
        )
        return field_name, cell, value

    for field_name in ("Solar Meter Constant", "Solar Multiplier"):
        if _has_source_field(record, field_name):
            cell = _source_cell(record, field_name)
            value = _read_decimal(
                record, field_name, unavailable_fields, seen_unavailable
            )
            return field_name, cell, value

    raw_value = source_metadata.get("solar_multiplier")
    field_name = "Solar k = (workbook configuration)"
    try:
        value = None if _is_blank(raw_value) else _decimal(raw_value)
    except (ValueError, InvalidOperation):
        value = None
    cell = {
        "value": _json_source_value(raw_value),
        "formula": None,
        "status": "provided" if value is not None else "not_configured",
        "source": "dataset_metadata.solar_multiplier",
    }
    if value is None:
        _add_unavailable(
            unavailable_fields,
            seen_unavailable,
            field_name,
            "solar_multiplier_not_configured",
            "No solar multiplier was found in the workbook configuration or source.",
        )
    return field_name, cell, value


def _warning(
    code: str,
    message: str,
    fields: list[str],
    values: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "severity": "warning",
        "message": message,
        "fields": fields,
        "values": values or {},
    }


def _calculate_channel(
    record: SourceRecord,
    *,
    channel: str,
    previous_field: str,
    present_field: str,
    recorded_field: str,
    multiplier_field: str,
    multiplier_value: Decimal | None,
    unavailable_fields: list[dict[str, str]],
    seen_unavailable: set[tuple[str, str]],
    warnings: list[dict[str, Any]],
) -> tuple[dict[str, Any], Decimal | None]:
    previous = _read_decimal(
        record, previous_field, unavailable_fields, seen_unavailable
    )
    present = _read_decimal(
        record, present_field, unavailable_fields, seen_unavailable
    )
    observed = _read_decimal(
        record, recorded_field, unavailable_fields, seen_unavailable
    )
    difference = present - previous if previous is not None and present is not None else None
    if multiplier_value is not None and multiplier_value <= 0:
        warnings.append(
            _warning(
                "invalid_meter_multiplier",
                f"{channel.title()} meter multiplier must be greater than zero.",
                [multiplier_field],
                {"multiplier": format(multiplier_value, "f")},
            )
        )
        return {
            "status": "invalid_multiplier",
            "register_difference": _calculated_number(difference),
            "multiplier": _calculated_number(multiplier_value),
            "calculated_consumption_kwh": None,
            "source_recorded_consumption_kwh": _calculated_number(observed),
            "calculated_minus_source_kwh": None,
        }, None
    if previous is None or present is None or multiplier_value is None:
        warnings.append(
            _warning(
                "missing_calculation_input",
                f"{channel.title()} consumption cannot be calculated without both readings and a positive multiplier.",
                [previous_field, present_field, multiplier_field],
            )
        )
        return {
            "status": "incomplete",
            "register_difference": _calculated_number(difference),
            "multiplier": _calculated_number(multiplier_value),
            "calculated_consumption_kwh": None,
            "source_recorded_consumption_kwh": _calculated_number(observed),
            "calculated_minus_source_kwh": None,
        }, None

    if difference is None:
        raise AssertionError("Register difference must exist when both readings exist")
    calculated = difference * multiplier_value
    status = "invalid_register_difference" if difference < 0 else "calculated"
    if difference < 0:
        warnings.append(
            _warning(
                "negative_register_difference",
                f"{channel.title()} present register reading is below its previous reading.",
                [previous_field, present_field],
                {
                    "previous": format(previous, "f"),
                    "present": format(present, "f"),
                    "difference": format(difference, "f"),
                },
            )
        )
    calculated_minus_source = (
        calculated - observed if observed is not None else None
    )
    if calculated_minus_source is not None and abs(calculated_minus_source) > TOLERANCE:
        status = "mismatch" if difference >= 0 else status
        warnings.append(
            _warning(
                "consumption_calculation_mismatch",
                f"{channel.title()} calculated consumption differs from the source value.",
                [previous_field, present_field, multiplier_field, recorded_field],
                {
                    "calculated": format(calculated, "f"),
                    "source_recorded": format(observed, "f"),
                    "difference": format(calculated_minus_source, "f"),
                },
            )
        )
    return {
        "status": status,
        "register_difference": _calculated_number(difference),
        "multiplier": _calculated_number(multiplier_value),
        "calculated_consumption_kwh": _calculated_number(calculated),
        "source_recorded_consumption_kwh": _calculated_number(observed),
        "calculated_minus_source_kwh": _calculated_number(calculated_minus_source),
    }, None if difference < 0 else calculated


def _solar_not_read(record: SourceRecord) -> bool:
    notes = record.value("Notes")
    return (
        isinstance(notes, str)
        and "solar" in notes.casefold()
        and "not read" in notes.casefold()
    )


def _calculate_solar(
    record: SourceRecord,
    *,
    multiplier_field: str,
    multiplier_value: Decimal | None,
    unavailable_fields: list[dict[str, str]],
    seen_unavailable: set[tuple[str, str]],
    warnings: list[dict[str, Any]],
    validation_findings: list[Finding],
) -> tuple[dict[str, Any], Decimal | None]:
    previous_field, present_field = SOLAR_READINGS
    previous = _read_decimal(
        record, previous_field, unavailable_fields, seen_unavailable
    )
    present = _read_decimal(
        record, present_field, unavailable_fields, seen_unavailable
    )
    source_generation = _read_decimal(
        record,
        "Solar Generated (kWh)",
        unavailable_fields,
        seen_unavailable,
    )
    difference = present - previous if previous is not None and present is not None else None
    continuity_findings = [
        asdict(finding)
        for finding in validation_findings
        if finding.code == "meter_reading_continuity_mismatch"
        and any("Solar" in field for field in finding.fields)
    ]

    if _solar_not_read(record):
        code = (
            "solar_meter_not_read_zero_difference"
            if difference == 0
            else "solar_meter_not_read"
        )
        message = (
            "Source notes say the solar meter was not read; zero register difference is ambiguous, not confirmed zero generation."
            if difference == 0
            else "Source notes say the solar meter was not read; solar generation is unavailable."
        )
        warnings.append(
            _warning(code, message, [*SOLAR_READINGS, "Notes"])
        )
        return {
            "status": "ambiguous_not_read",
            "register_difference": _calculated_number(difference),
            "multiplier": _calculated_number(multiplier_value),
            "calculated_generation_kwh": None,
            "source_reported_generation_kwh": _calculated_number(
                source_generation
            ),
            "calculated_minus_source_kwh": None,
            "continuity_findings": continuity_findings,
            "aggregate_exclusion_reason": None,
        }, None

    if multiplier_value is not None and multiplier_value <= 0:
        warnings.append(
            _warning(
                "invalid_meter_multiplier",
                "Solar meter multiplier must be greater than zero.",
                [multiplier_field],
                {"multiplier": format(multiplier_value, "f")},
            )
        )
        return {
            "status": "invalid_multiplier",
            "register_difference": _calculated_number(difference),
            "multiplier": _calculated_number(multiplier_value),
            "calculated_generation_kwh": None,
            "source_reported_generation_kwh": _calculated_number(
                source_generation
            ),
            "calculated_minus_source_kwh": None,
            "continuity_findings": continuity_findings,
            "aggregate_exclusion_reason": None,
        }, None
    if previous is None or present is None or multiplier_value is None:
        warnings.append(
            _warning(
                "missing_calculation_input",
                "Solar generation requires both solar readings and a configured positive multiplier.",
                [*SOLAR_READINGS, multiplier_field],
            )
        )
        return {
            "status": "incomplete",
            "register_difference": _calculated_number(difference),
            "multiplier": _calculated_number(multiplier_value),
            "calculated_generation_kwh": None,
            "source_reported_generation_kwh": _calculated_number(
                source_generation
            ),
            "calculated_minus_source_kwh": None,
            "continuity_findings": continuity_findings,
            "aggregate_exclusion_reason": None,
        }, None

    if difference is None:
        raise AssertionError("Solar register difference must exist when both readings exist")
    calculated = difference * multiplier_value
    status = "invalid_register_difference" if difference < 0 else "calculated"
    if difference < 0:
        warnings.append(
            _warning(
                "negative_register_difference",
                "Solar present register reading is below its previous reading.",
                [*SOLAR_READINGS],
                {
                    "previous": format(previous, "f"),
                    "present": format(present, "f"),
                    "difference": format(difference, "f"),
                },
            )
        )
    calculated_minus_source = (
        calculated - source_generation if source_generation is not None else None
    )
    if calculated_minus_source is not None and abs(calculated_minus_source) > TOLERANCE:
        status = "mismatch" if difference >= 0 else status
        warnings.append(
            _warning(
                "consumption_calculation_mismatch",
                "Solar calculated generation differs from the source value.",
                [*SOLAR_READINGS, multiplier_field, "Solar Generated (kWh)"],
                {
                    "calculated": format(calculated, "f"),
                    "source_recorded": format(source_generation, "f"),
                    "difference": format(calculated_minus_source, "f"),
                },
            )
        )
    aggregate_exclusion_reason = (
        "meter_reading_continuity_mismatch"
        if continuity_findings
        else "invalid_register_difference"
        if difference < 0
        else None
    )
    return {
        "status": status,
        "register_difference": _calculated_number(difference),
        "multiplier": _calculated_number(multiplier_value),
        "calculated_generation_kwh": _calculated_number(calculated),
        "source_reported_generation_kwh": _calculated_number(
            source_generation
        ),
        "calculated_minus_source_kwh": _calculated_number(
            calculated_minus_source
        ),
        "continuity_findings": continuity_findings,
        "aggregate_exclusion_reason": aggregate_exclusion_reason,
    }, None if aggregate_exclusion_reason else calculated


def _component_not_applicable(record: SourceRecord, field_name: str) -> bool:
    notes = record.value("Notes")
    if field_name != "P&G Surcharge (Rs)" or not isinstance(notes, str):
        return False
    normalized_notes = notes.casefold()
    mentions_pg = "p&g" in normalized_notes or "p and g" in normalized_notes
    explicitly_absent = any(
        phrase in normalized_notes
        for phrase in ("not present", "not applicable", "not on the bill", "no p&g")
    )
    return mentions_pg and explicitly_absent


def _bill_reconciliation(
    record: SourceRecord,
    unavailable_fields: list[dict[str, str]],
    seen_unavailable: set[tuple[str, str]],
    warnings: list[dict[str, Any]],
) -> dict[str, Any]:
    components: dict[str, dict[str, Any]] = {}
    component_values: list[Decimal] = []
    component_complete = True
    for field_name in BILL_COMPONENT_FIELDS:
        raw_cell = _source_cell(record, field_name)
        value = _field_decimal(record, field_name)
        if value is not None:
            components[field_name] = {
                **raw_cell,
                "status": "provided",
                "reconciliation_contribution_rs": _calculated_number(
                    value, money=True
                ),
            }
            component_values.append(value)
        elif _component_not_applicable(record, field_name):
            components[field_name] = {
                **raw_cell,
                "status": "not_applicable_explicitly_noted",
                "reconciliation_contribution_rs": 0.0,
            }
        else:
            reason, message = _unavailable_reason(record, field_name)
            _add_unavailable(
                unavailable_fields,
                seen_unavailable,
                field_name,
                reason,
                message,
            )
            components[field_name] = {
                **raw_cell,
                "status": "unknown",
                "reconciliation_contribution_rs": None,
            }
            component_complete = False

    total_bill = _read_decimal(
        record, "Total Bill (Rs)", unavailable_fields, seen_unavailable
    )
    if total_bill is None:
        component_complete = False
    known_sum = sum(component_values, Decimal(0))
    component_sum = known_sum if component_complete else None
    component_difference = (
        component_sum - total_bill
        if component_sum is not None and total_bill is not None
        else None
    )
    component_status = "incomplete"
    if component_difference is not None:
        component_status = (
            "reconciled"
            if abs(component_difference) <= TOLERANCE
            else "mismatch"
        )
        if component_status == "mismatch":
            warnings.append(
                _warning(
                    "bill_component_total_mismatch",
                    "Complete bill component sum differs from the recorded Total Bill.",
                    [*BILL_COMPONENT_FIELDS, "Total Bill (Rs)"],
                    {
                        "component_sum_rs": format(component_sum, "f"),
                        "recorded_total_bill_rs": format(total_bill, "f"),
                        "difference_rs": format(component_difference, "f"),
                    },
                )
            )

    net_inputs: dict[str, Decimal | None] = {}
    for field_name in BILL_RECONCILIATION_FIELDS:
        net_inputs[field_name] = _read_decimal(
            record, field_name, unavailable_fields, seen_unavailable
        )
    total_for_payable = net_inputs["Total Bill (Rs)"]
    arrears = net_inputs["Arrears (Rs)"]
    credits = net_inputs["Credits & Adj. - IOD (Rs)"]
    payable = net_inputs["Net Payable (Rs)"]
    expected_payable = (
        total_for_payable + arrears + credits
        if total_for_payable is not None
        and arrears is not None
        and credits is not None
        else None
    )
    payable_difference = (
        expected_payable - payable
        if expected_payable is not None and payable is not None
        else None
    )
    payable_status = "incomplete"
    if payable_difference is not None:
        payable_status = (
            "reconciled"
            if abs(payable_difference) <= TOLERANCE
            else "mismatch"
        )
        if payable_status == "mismatch":
            warnings.append(
                _warning(
                    "net_payable_mismatch",
                    "Total Bill plus signed arrears and credits differs from Net Payable.",
                    list(BILL_RECONCILIATION_FIELDS),
                    {
                        "calculated_net_payable_rs": format(
                            expected_payable, "f"
                        ),
                        "recorded_net_payable_rs": format(payable, "f"),
                        "difference_rs": format(payable_difference, "f"),
                    },
                )
            )

    return {
        "component_total": {
            "status": component_status,
            "components": components,
            "recorded_total_bill_rs": _calculated_number(
                total_bill, money=True
            ),
            "known_components_sum_rs": _calculated_number(
                known_sum, money=True
            ),
            "component_sum_rs": _calculated_number(
                component_sum, money=True
            ),
            "difference_rs": _calculated_number(
                component_difference, money=True
            ),
            "tolerance_rs": format(TOLERANCE, "f"),
        },
        "net_payable": {
            "status": payable_status,
            "total_bill_rs": _calculated_number(
                total_for_payable, money=True
            ),
            "arrears_rs": _calculated_number(arrears, money=True),
            "signed_credits_adjustments_rs": _calculated_number(
                credits, money=True
            ),
            "calculated_net_payable_rs": _calculated_number(
                expected_payable, money=True
            ),
            "recorded_net_payable_rs": _calculated_number(
                payable, money=True
            ),
            "difference_rs": _calculated_number(
                payable_difference, money=True
            ),
            "tolerance_rs": format(TOLERANCE, "f"),
        },
    }


def _record_calculations(
    record: ValidatedRecord, source_metadata: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Decimal | None]]:
    source = record.source
    unavailable_fields: list[dict[str, str]] = []
    seen_unavailable: set[tuple[str, str]] = set()
    calculation_warnings: list[dict[str, Any]] = []
    multipliers: dict[str, dict[str, Any]] = {}
    multiplier_values: dict[str, Decimal | None] = {}
    for channel in ("import", "export", "solar"):
        field_name, cell, value = _multiplier(
            source,
            channel,
            source_metadata,
            unavailable_fields,
            seen_unavailable,
        )
        multipliers[channel] = {"field": field_name, **cell}
        multiplier_values[channel] = value

    import_calculation, import_result = _calculate_channel(
        source,
        channel="import",
        previous_field=IMPORT_READINGS[0],
        present_field=IMPORT_READINGS[1],
        recorded_field=RECORDED_CONSUMPTION["import"],
        multiplier_field=multipliers["import"]["field"],
        multiplier_value=multiplier_values["import"],
        unavailable_fields=unavailable_fields,
        seen_unavailable=seen_unavailable,
        warnings=calculation_warnings,
    )
    export_calculation, export_result = _calculate_channel(
        source,
        channel="export",
        previous_field=EXPORT_READINGS[0],
        present_field=EXPORT_READINGS[1],
        recorded_field=RECORDED_CONSUMPTION["export"],
        multiplier_field=multipliers["export"]["field"],
        multiplier_value=multiplier_values["export"],
        unavailable_fields=unavailable_fields,
        seen_unavailable=seen_unavailable,
        warnings=calculation_warnings,
    )
    net_result = (
        import_result - export_result
        if import_result is not None and export_result is not None
        else None
    )
    source_net = _read_decimal(
        source,
        RECORDED_CONSUMPTION["net"],
        unavailable_fields,
        seen_unavailable,
    )
    net_difference = (
        net_result - source_net
        if net_result is not None and source_net is not None
        else None
    )
    net_status = "calculated" if net_result is not None else "incomplete"
    if net_difference is not None and abs(net_difference) > TOLERANCE:
        net_status = "mismatch"
        calculation_warnings.append(
            _warning(
                "net_consumption_mismatch",
                "Calculated net grid consumption differs from source Net Consumption.",
                [
                    "Import Units (kWh)",
                    "Export Units (kWh)",
                    "Net Consumption (kWh)",
                ],
                {
                    "calculated": format(net_result, "f"),
                    "source_recorded": format(source_net, "f"),
                    "difference": format(net_difference, "f"),
                },
            )
        )

    solar_calculation, solar_result = _calculate_solar(
        source,
        multiplier_field=multipliers["solar"]["field"],
        multiplier_value=multiplier_values["solar"],
        unavailable_fields=unavailable_fields,
        seen_unavailable=seen_unavailable,
        warnings=calculation_warnings,
        validation_findings=record.findings,
    )
    bill_reconciliation = _bill_reconciliation(
        source,
        unavailable_fields,
        seen_unavailable,
        calculation_warnings,
    )
    existing_findings = [asdict(finding) for finding in record.findings]
    grid_status = (
        "calculated"
        if import_calculation["calculated_consumption_kwh"] is not None
        and export_calculation["calculated_consumption_kwh"] is not None
        and net_result is not None
        else "incomplete"
    )
    any_calculated = any(
        value is not None
        for value in (import_result, export_result, net_result)
    ) or solar_result is not None
    components_complete = (
        bill_reconciliation["component_total"]["status"] != "incomplete"
        and bill_reconciliation["net_payable"]["status"] != "incomplete"
    )
    calculation_status = (
        "complete"
        if grid_status == "calculated"
        and solar_result is not None
        and components_complete
        else "partial"
        if any_calculated
        else "unavailable"
    )
    output = {
        "source_reference": source.source_reference,
        "period_start": (
            record.period_start.isoformat() if record.period_start else None
        ),
        "period_end": record.period_end.isoformat() if record.period_end else None,
        "evidence_status": record.evidence_status,
        "validation_status": record.validation_status,
        "calculation_status": calculation_status,
        "source_values": {
            "month": _source_cell(source, "Month"),
            "billing_from": _source_cell(source, "Billing From"),
            "billing_to": _source_cell(source, "Billing To (Reading Date)"),
            "import_readings": {
                field: _source_cell(source, field) for field in IMPORT_READINGS
            },
            "export_readings": {
                field: _source_cell(source, field) for field in EXPORT_READINGS
            },
            "solar_readings": {
                field: _source_cell(source, field) for field in SOLAR_READINGS
            },
            "meter_multipliers": multipliers,
            "recorded_consumption": {
                field: _source_cell(source, field)
                for field in (
                    "Import Units (kWh)",
                    "Export Units (kWh)",
                    "Net Consumption (kWh)",
                    "Solar Generated (kWh)",
                )
            },
            "bill_components": {
                field: _source_cell(source, field)
                for field in BILL_COMPONENT_FIELDS
            },
            "bill_reconciliation_inputs": {
                field: _source_cell(source, field)
                for field in BILL_RECONCILIATION_FIELDS
            },
            "notes": _source_cell(source, "Notes"),
        },
        "calculated": {
            "grid": {
                "status": grid_status,
                "import": import_calculation,
                "export": export_calculation,
                "net_grid_consumption_kwh": _calculated_number(net_result),
                "net_minus_source_kwh": _calculated_number(net_difference),
                "net_source_comparison_status": net_status,
            },
            "solar_generation": solar_calculation,
            "bill_reconciliation": bill_reconciliation,
        },
        "unavailable_fields": unavailable_fields,
        "validation_findings": existing_findings,
        "warnings": calculation_warnings,
    }
    internal = {
        "import_kwh": import_result,
        "export_kwh": export_result,
        "net_kwh": net_result,
        "solar_kwh": solar_result,
    }
    return output, internal


def _status_counts(records: list[dict[str, Any]], field_name: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        status = record[field_name]
        counts[status] = counts.get(status, 0) + 1
    return counts


def _evidence_totals(
    records: list[dict[str, Any]],
    internal_values: list[dict[str, Decimal | None]],
) -> dict[str, dict[str, Any]]:
    statuses = ("verified_actual", "unverified_actual", "estimated", "missing", "rejected")
    totals: dict[str, dict[str, Any]] = {}
    for status in statuses:
        indexes = [
            index
            for index, record in enumerate(records)
            if record["evidence_status"] == status
        ]
        group: dict[str, Any] = {
            "record_count": len(indexes),
        }
        for value_name in ("import_kwh", "export_kwh", "net_kwh", "solar_kwh"):
            values = [
                internal_values[index][value_name]
                for index in indexes
                if internal_values[index][value_name] is not None
            ]
            group[value_name] = (
                _calculated_number(sum(values, Decimal(0)))
                if values
                else None
            )
            group[f"{value_name}_calculated_record_count"] = len(values)
        totals[status] = group
    return totals


def calculate_energy_report(validation_report: ValidationReport) -> dict[str, Any]:
    """Calculate read-only grid, solar, and bill results for validated records."""
    records: list[dict[str, Any]] = []
    internal_values: list[dict[str, Decimal | None]] = []
    for record in validation_report.records:
        output, internal = _record_calculations(
            record, validation_report.source_metadata
        )
        records.append(output)
        internal_values.append(internal)

    validation_findings = [
        asdict(finding) for finding in validation_report.findings
    ]
    return {
        "source": {
            "path": validation_report.source_path,
            "sha256": validation_report.source_sha256,
            "format": validation_report.source_format,
            "sheet": validation_report.source_sheet,
            "formula_count": validation_report.source_metadata.get(
                "formula_count", 0
            ),
            "uncached_formula_count": validation_report.source_metadata.get(
                "uncached_formula_count", 0
            ),
            "solar_multiplier": _json_source_value(
                validation_report.source_metadata.get("solar_multiplier")
            ),
            "solar_multiplier_source": (
                "dataset_metadata.solar_multiplier"
                if validation_report.source_metadata.get("solar_multiplier")
                is not None
                else None
            ),
        },
        "calculation_policy": {
            "numeric_type": "Decimal",
            "tolerance": format(TOLERANCE, "f"),
            "grid_import": (
                "(Import Rdg - Present - Import Rdg - Previous) x source Meter Constant"
            ),
            "grid_export": (
                "(Export Rdg - Present - Export Rdg - Previous) x source Meter Constant"
            ),
            "net_grid_consumption": "Calculated import kWh - calculated export kWh",
            "solar_generation": (
                "(Solar Rdg - Present - Solar Rdg - Previous) x configured solar multiplier"
            ),
            "bill_component_difference": (
                "Complete component sum - recorded Total Bill"
            ),
            "net_payable_difference": (
                "Total Bill + signed Arrears + signed Credits/Adjustments - Net Payable"
            ),
            "blank_components": (
                "Unknown unless a source note explicitly establishes not applicable."
            ),
        },
        "summary": {
            "record_count": len(records),
            "evidence_status_counts": _status_counts(
                records, "evidence_status"
            ),
            "calculation_status_counts": _status_counts(
                records, "calculation_status"
            ),
            "grid_status_counts": _status_counts(
                [
                    {"status": record["calculated"]["grid"]["status"]}
                    for record in records
                ],
                "status",
            ),
            "solar_status_counts": _status_counts(
                [
                    {"status": record["calculated"]["solar_generation"]["status"]}
                    for record in records
                ],
                "status",
            ),
            "bill_component_reconciliation_status_counts": _status_counts(
                [
                    {
                        "status": record["calculated"]["bill_reconciliation"][
                            "component_total"
                        ]["status"]
                    }
                    for record in records
                ],
                "status",
            ),
            "net_payable_reconciliation_status_counts": _status_counts(
                [
                    {
                        "status": record["calculated"]["bill_reconciliation"][
                            "net_payable"
                        ]["status"]
                    }
                    for record in records
                ],
                "status",
            ),
            "solar_meter_not_read_records": sum(
                record["calculated"]["solar_generation"]["status"]
                == "ambiguous_not_read"
                for record in records
            ),
            "solar_continuity_excluded_record_count": sum(
                record["calculated"]["solar_generation"][
                    "calculated_generation_kwh"
                ]
                is not None
                and bool(
                    record["calculated"]["solar_generation"]["continuity_findings"]
                )
                for record in records
            ),
            "unavailable_field_count": sum(
                len(record["unavailable_fields"]) for record in records
            ),
            "validation_finding_count": len(validation_findings),
            "calculation_warning_count": sum(
                len(record["warnings"]) for record in records
            ),
            "database_writes": 0,
        },
        "calculated_totals_by_evidence_status": _evidence_totals(
            records, internal_values
        ),
        "records": records,
        "validation_findings": validation_findings,
    }
