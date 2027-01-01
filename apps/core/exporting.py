import csv
import datetime as dt
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone

XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _safe_text(value):
    """Stop spreadsheet programs from running text that starts like a formula."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def _clean(value, for_excel):
    if value is None:
        return ""
    if isinstance(value, dt.datetime):
        if timezone.is_aware(value):
            value = timezone.localtime(value).replace(tzinfo=None)
        return value if for_excel else value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, dt.date):
        return value if for_excel else value.isoformat()
    if isinstance(value, Decimal):
        return value if for_excel else format(value, "f")
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return _safe_text(value)


def _format_report(ws):
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    ws.row_dimensions[1].height = 22
    fill = PatternFill("solid", fgColor="493785")
    font = Font(color="FFFFFF", bold=True)
    for cell in ws[1]:
        cell.fill = fill
        cell.font = font
    for index, column in enumerate(ws.iter_cols(max_row=min(100, ws.max_row)), 1):
        width = max(len(str(cell.value or "")) for cell in column)
        ws.column_dimensions[get_column_letter(index)].width = min(48, max(14, width + 5))


def export_response(fmt, filename, headers, rows, sheet_title="Report", *, format_report=False):
    """Return a CSV or Excel download. `fmt` is 'csv' or 'xlsx'."""
    if fmt == "xlsx":
        from openpyxl import Workbook

        wb = Workbook()
        ws = wb.active
        ws.title = sheet_title[:31]
        ws.append([_safe_text(h) for h in headers])
        for row in rows:
            ws.append([_clean(v, True) for v in row])
        for idx, header in enumerate(headers, start=1):
            ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = max(12, min(40, len(str(header)) + 4))
        if format_report:
            _format_report(ws)
        response = HttpResponse(content_type=XLSX_TYPE)
        response["Content-Disposition"] = f'attachment; filename="{filename}.xlsx"'
        wb.save(response)
        return response
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
    response.write("\ufeff")  # lets Excel read UTF-8 correctly
    writer = csv.writer(response)
    writer.writerow([_safe_text(h) for h in headers])
    for row in rows:
        writer.writerow([_clean(v, False) for v in row])
    return response
