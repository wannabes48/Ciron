"""One way to export any table: ?export=csv | xlsx | pdf."""
import csv
import io
from datetime import date, datetime
from decimal import Decimal

from django.http import HttpResponse
from django.utils import timezone


def _cell(v):
    if isinstance(v, datetime):
        return timezone.localtime(v).replace(tzinfo=None) if timezone.is_aware(v) else v
    return v


def xlsx_bytes(title, header, rows):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "".join(ch for ch in (title or "Report") if ch not in "[]:*?/\\")[:31] or "Report"
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=13)
    ws.append([])
    ws.append(list(header))
    for c in ws[3]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="2F55CA")
        c.alignment = Alignment(vertical="center")
    widths = [len(str(h)) for h in header]
    for r in rows:
        r = [_cell(v) for v in r]
        ws.append(r)
        for i, v in enumerate(r):
            widths[i] = max(widths[i], min(len(str(v)), 50))
            cell = ws.cell(row=ws.max_row, column=i + 1)
            if isinstance(v, Decimal):
                cell.number_format = "#,##0.00"
            elif isinstance(v, datetime):
                cell.number_format = "dd mmm yyyy hh:mm"
            elif isinstance(v, date):
                cell.number_format = "dd mmm yyyy"
    for i, w in enumerate(widths):
        ws.column_dimensions[get_column_letter(i + 1)].width = w + 3
    ws.freeze_panes = "A4"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_response(fmt, filename, header, rows, *, title="", business=None, numeric_cols=None):
    """filename without extension. Returns an attachment response for csv, xlsx or pdf."""
    rows = list(rows)
    if fmt == "xlsx":
        resp = HttpResponse(xlsx_bytes(title or filename, header, rows),
                            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        ext = "xlsx"
    elif fmt == "pdf":
        from .pdf import table_document

        if numeric_cols is None:
            numeric_cols = {i for i, v in enumerate(rows[0]) if isinstance(v, (int, float, Decimal))} if rows else set()
        resp = HttpResponse(table_document(business, title or filename, filename.replace("_", " "), header, rows, numeric_cols),
                            content_type="application/pdf")
        ext = "pdf"
    else:
        resp = HttpResponse(content_type="text/csv")
        w = csv.writer(resp)
        w.writerow(header)
        w.writerows(rows)
        ext = "csv"
    resp["Content-Disposition"] = f'attachment; filename="{filename}.{ext}"'
    return resp
