"""Bounded personnel import parsing. Parsing never writes account data."""
import csv
import io
import zipfile

from django.core.exceptions import ValidationError
from openpyxl import load_workbook

COLUMNS = ("employee_id", "username", "email", "first_name", "last_name",
           "role", "branch_codes", "primary_branch")
MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 500
MAX_EXPANDED_BYTES = 20 * 1024 * 1024


def parse_upload(upload):
    raw = upload.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValidationError("File must not exceed 2 MB.")
    name = upload.name.lower()
    try:
        if name.endswith(".csv"):
            return _parse_rows(csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True))
        if name.endswith(".xlsx"):
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                entries = archive.infolist()
                if len(entries) > 1000 or sum(e.file_size for e in entries) > MAX_EXPANDED_BYTES:
                    raise ValidationError("Workbook exceeds the expanded size limit.")
                if any("vbaproject" in e.filename.lower() or e.filename.lower().startswith("xl/externallinks/") for e in entries):
                    raise ValidationError("Macros and external links are not supported.")
            book = load_workbook(io.BytesIO(raw), read_only=True, data_only=False, keep_links=False)
            try:
                if len(book.worksheets) != 1:
                    raise ValidationError("Use a workbook with exactly one worksheet.")
                sheet = book.worksheets[0]
                if sheet.max_column and sheet.max_column > 32:
                    raise ValidationError("Too many columns.")
                return _parse_rows(_xlsx_rows(sheet))
            finally:
                book.close()
    except ValidationError:
        raise
    except (ValueError, TypeError, OSError, csv.Error, zipfile.BadZipFile, KeyError, SyntaxError) as exc:
        raise ValidationError("Invalid or unreadable import file.") from exc
    raise ValidationError("Upload a CSV or XLSX file.")


def _xlsx_rows(sheet):
    for row in sheet.iter_rows():
        if any(cell.data_type in ("f", "e") for cell in row):
            raise ValidationError("Formulas and spreadsheet error cells are not allowed.")
        yield [cell.value for cell in row]


def _parse_rows(rows):
    rows = iter(rows)
    header = [str(v or "").strip().lower() for v in next(rows, [])]
    if len(header) > 32 or len(set(header)) != len(header) or not (set(COLUMNS) - {"role"}).issubset(header):
        raise ValidationError("Use the personnel import template with unique required column headers.")
    allowed_extra = {"original_row", "error_code", "error_notes", "suggested_action", "admin_notes"}
    if set(header) - set(COLUMNS) - allowed_extra:
        raise ValidationError("Unexpected import columns.")
    result = []
    for number, row in enumerate(rows, 2):
        if number > MAX_ROWS + 1:
            raise ValidationError("Import at most 500 rows per file.")
        if not any(v is not None and str(v).strip() for v in row):
            continue
        if len(row) != len(header):
            raise ValidationError(f"Row {number} has an incorrect number of columns.")
        values = {}
        for key, value in zip(header, row):
            if key not in COLUMNS:
                continue
            value = "" if value is None else str(value).strip()
            if len(value) > 500 or value.startswith("="):
                raise ValidationError(f"Row {number} contains an unsupported cell value.")
            values[key] = value
        values.setdefault("role", "Personnel")
        result.append({"original_row": number, **values})
    if not result:
        raise ValidationError("The file contains no personnel rows.")
    return result


def safe_export_cell(value):
    """Prevent spreadsheet formula execution in downloadable correction CSVs."""
    value = str(value if value is not None else "")
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value
