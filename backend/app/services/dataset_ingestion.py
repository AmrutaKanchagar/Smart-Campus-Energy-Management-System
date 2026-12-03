"""Read-only ingestion of supported spreadsheet and CSV source files."""

from __future__ import annotations

import csv
import hashlib
from zipfile import BadZipFile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

REQUIRED_COLUMNS = {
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

COLUMN_ALIASES = {
    "Billing To": "Billing To (Reading Date)",
    "Import Reading - Present": "Import Rdg - Present",
    "Import Reading - Previous": "Import Rdg - Previous",
    "Export Reading - Present": "Export Rdg - Present",
    "Export Reading - Previous": "Export Rdg - Previous",
    "Solar Reading - Present": "Solar Rdg - Present",
    "Solar Reading - Previous": "Solar Rdg - Previous",
}


class DatasetIngestionError(ValueError):
    """Raised when a source file cannot be parsed into monthly records."""


@dataclass(slots=True)
class SourceRecord:
    source_reference: str
    sheet_name: str
    row_number: int
    raw_values: dict[str, Any]
    formulas: dict[str, str] = field(default_factory=dict)
    calculated_values: dict[str, Any] = field(default_factory=dict)

    def value(self, column: str) -> Any:
        """Return a cached formula result where available, otherwise raw input."""
        if column in self.formulas:
            return self.calculated_values.get(column)
        return self.raw_values.get(column)


@dataclass(slots=True)
class IngestedDataset:
    source_path: Path
    records: list[SourceRecord]
    metadata: dict[str, Any]


def _column_name(value: Any) -> str | None:
    if value is None:
        return None
    name = str(value).strip()
    if not name:
        return None
    return COLUMN_ALIASES.get(name, name)


def _is_empty_row(values: dict[str, Any], formulas: dict[str, str]) -> bool:
    return not any(value is not None and value != "" for value in values.values()) and not formulas


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_headers(headers: list[str | None], source: str) -> list[str]:
    normalized = [header for header in headers if header is not None]
    duplicates = sorted({header for header in normalized if normalized.count(header) > 1})
    if duplicates:
        raise DatasetIngestionError(
            f"{source} contains duplicate column headings: {', '.join(duplicates)}"
        )
    missing = sorted(REQUIRED_COLUMNS - set(normalized))
    if missing:
        raise DatasetIngestionError(
            f"{source} is missing required columns: {', '.join(missing)}"
        )
    return normalized


def _extract_solar_multiplier(worksheet: Any) -> float | None:
    for row in worksheet.iter_rows(min_row=1, max_row=min(8, worksheet.max_row)):
        for cell in row:
            if isinstance(cell.value, str) and cell.value.strip().casefold() == "solar k =":
                adjacent = worksheet.cell(row=cell.row, column=cell.column + 1).value
                if isinstance(adjacent, (int, float)):
                    return float(adjacent)
    return None


def _read_excel(path: Path, sheet_name: str) -> IngestedDataset:
    try:
        formula_book = load_workbook(path, data_only=False, read_only=False, keep_links=False)
        value_book = load_workbook(path, data_only=True, read_only=False, keep_links=False)
    except (OSError, BadZipFile, InvalidFileException, ValueError) as exc:
        raise DatasetIngestionError(
            f"Unable to read Excel workbook {path.name}: {type(exc).__name__}"
        ) from exc

    try:
        if sheet_name not in formula_book.sheetnames:
            raise DatasetIngestionError(f"Worksheet {sheet_name!r} was not found")
        worksheet = formula_book[sheet_name]
        value_sheet = value_book[sheet_name]
        header_row = None
        headings: list[str | None] = []
        for row_number in range(1, min(worksheet.max_row, 30) + 1):
            candidate = [
                _column_name(worksheet.cell(row_number, column).value)
                for column in range(1, worksheet.max_column + 1)
            ]
            if REQUIRED_COLUMNS.issubset({name for name in candidate if name}):
                header_row = row_number
                headings = candidate
                break
        if header_row is None:
            raise DatasetIngestionError(
                f"Worksheet {sheet_name!r} has no row containing all required headings"
            )
        _validate_headers(headings, f"Worksheet {sheet_name!r}")

        records: list[SourceRecord] = []
        formula_count = 0
        uncached_formula_count = 0
        last_column = get_column_letter(worksheet.max_column)
        for row_number in range(header_row + 1, worksheet.max_row + 1):
            raw_values: dict[str, Any] = {}
            formulas: dict[str, str] = {}
            calculated_values: dict[str, Any] = {}
            for column, heading in enumerate(headings, start=1):
                if heading is None:
                    continue
                cell = worksheet.cell(row_number, column)
                cached_value = value_sheet.cell(row_number, column).value
                if cell.data_type == "f":
                    formulas[heading] = str(cell.value)
                    calculated_values[heading] = cached_value
                    formula_count += 1
                    if cached_value is None:
                        uncached_formula_count += 1
                else:
                    raw_values[heading] = cell.value
            if _is_empty_row(raw_values, formulas):
                continue
            if not any(raw_values.get(column) is not None for column in ("Month", "Billing From")):
                continue
            records.append(
                SourceRecord(
                    source_reference=(
                        f"{path.name}:{sheet_name}!A{row_number}:{last_column}{row_number}"
                    ),
                    sheet_name=sheet_name,
                    row_number=row_number,
                    raw_values=raw_values,
                    formulas=formulas,
                    calculated_values=calculated_values,
                )
            )

        metadata: dict[str, Any] = {
            "format": "xlsx",
            "sheet_name": sheet_name,
            "sheet_names": formula_book.sheetnames,
            "header_row": header_row,
            "headers": [header for header in headings if header is not None],
            "formula_count": formula_count,
            "uncached_formula_count": uncached_formula_count,
            "solar_multiplier": _extract_solar_multiplier(worksheet),
            "summary": _read_summary_sheet(value_book),
            "workbook_sha256": _file_sha256(path),
        }
        return IngestedDataset(path, records, metadata)
    finally:
        formula_book.close()
        value_book.close()


def _read_summary_sheet(workbook: Any) -> dict[str, Any] | None:
    if "Summary" not in workbook.sheetnames:
        return None
    worksheet = workbook["Summary"]
    heading_row = None
    headings: dict[str, int] = {}
    for row_number in range(1, min(worksheet.max_row, 20) + 1):
        candidate = {
            str(worksheet.cell(row_number, column).value).strip(): column
            for column in range(1, worksheet.max_column + 1)
            if worksheet.cell(row_number, column).value is not None
        }
        if {"Year", "Import (kWh)", "Export (kWh)", "Net Consumption (kWh)"}.issubset(candidate):
            heading_row = row_number
            headings = candidate
            break
    if heading_row is None:
        return None

    metric_names = {
        "Import (kWh)": "import_kwh",
        "Export (kWh)": "export_kwh",
        "Net Consumption (kWh)": "net_kwh",
        "Solar Generated (kWh)": "solar_kwh",
    }
    annual_totals: dict[int, dict[str, Any]] = {}
    averages: dict[str, Any] | None = None
    monthly_values: list[dict[str, Any]] = []
    for row_number in range(heading_row + 1, worksheet.max_row + 1):
        label = worksheet.cell(row_number, 1).value
        year_value = worksheet.cell(row_number, headings["Year"]).value
        if str(label).strip().casefold() == "total" and isinstance(year_value, (int, float)):
            annual_totals[int(year_value)] = {
                metric: worksheet.cell(row_number, headings[heading]).value
                for heading, metric in metric_names.items()
                if heading in headings
            }
        elif str(label).strip().casefold() == "average per billed month":
            averages = {
                metric: worksheet.cell(row_number, headings[heading]).value
                for heading, metric in metric_names.items()
                if heading in headings
            }
        elif isinstance(year_value, (int, float)) and "Billing From" in headings:
            start = worksheet.cell(row_number, headings["Billing From"]).value
            if isinstance(start, datetime):
                monthly_values.append(
                    {
                        "year": int(year_value),
                        "month": start.month,
                        **{
                            metric: worksheet.cell(row_number, headings[heading]).value
                            for heading, metric in metric_names.items()
                            if heading in headings
                        },
                    }
                )
    return {
        "annual_totals": annual_totals,
        "averages": averages,
        "monthly_values": monthly_values,
    }


def _read_csv(path: Path) -> IngestedDataset:
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if reader.fieldnames is None:
                raise DatasetIngestionError("CSV file has no header row")
            headings = [_column_name(value) for value in reader.fieldnames]
            _validate_headers(headings, f"CSV file {path.name}")
            records: list[SourceRecord] = []
            for row_number, row in enumerate(reader, start=2):
                raw_values = {
                    heading: row.get(original)
                    for original, heading in zip(reader.fieldnames, headings)
                    if heading is not None
                }
                raw_values = {
                    key: (value.strip() if isinstance(value, str) else value)
                    for key, value in raw_values.items()
                }
                if _is_empty_row(raw_values, {}):
                    continue
                if not any(raw_values.get(column) for column in ("Month", "Billing From")):
                    continue
                records.append(
                    SourceRecord(
                        source_reference=f"{path.name}:row {row_number}",
                        sheet_name="CSV",
                        row_number=row_number,
                        raw_values=raw_values,
                    )
                )
    except DatasetIngestionError:
        raise
    except (OSError, UnicodeError, csv.Error) as exc:
        raise DatasetIngestionError(f"Unable to read CSV file {path.name}") from exc

    return IngestedDataset(
        path,
        records,
        {
            "format": "csv",
            "sheet_name": "CSV",
            "sheet_names": [],
            "header_row": 1,
            "headers": headings,
            "formula_count": 0,
            "uncached_formula_count": 0,
            "solar_multiplier": None,
            "summary": None,
            "workbook_sha256": _file_sha256(path),
        },
    )


def read_dataset(path: str | Path, sheet_name: str = "Bill Details") -> IngestedDataset:
    """Read an XLSX worksheet or CSV without modifying its source file."""
    source_path = Path(path)
    if not source_path.is_file():
        raise DatasetIngestionError(f"Source file does not exist: {source_path}")
    suffix = source_path.suffix.casefold()
    if suffix == ".xlsx":
        return _read_excel(source_path, sheet_name)
    if suffix == ".csv":
        return _read_csv(source_path)
    raise DatasetIngestionError("Supported source formats are .xlsx and .csv")


def parse_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        for pattern in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
            try:
                return datetime.strptime(text, pattern).date()
            except ValueError:
                continue
    raise ValueError(f"Expected an ISO date, got {value!r}")

