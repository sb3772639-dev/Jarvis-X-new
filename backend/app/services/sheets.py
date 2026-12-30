"""Excel/CSV engine — parse uploads into previews, build exports.

Bounded on purpose: a hostile 100 MB sheet must not melt the API, so
previews are capped at MAX_SHEETS x MAX_ROWS x MAX_COLS cells.
"""
from __future__ import annotations

import csv
import io
from typing import Any

MAX_SHEETS = 5
MAX_ROWS = 200
MAX_COLS = 50
MAX_CELL_CHARS = 500


def _clean(value: Any) -> Any:
    """Excel dates stay datetime → ISO strings; everything else bounded."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        # Excel sometimes hands floats for integers (1.0) — keep ints clean.
        if isinstance(value, float) and value.is_integer():
            return int(value)
        return value
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:  # noqa: BLE001 — odd date-like object
            return str(value)[:MAX_CELL_CHARS]
    text = str(value)
    return text if len(text) <= MAX_CELL_CHARS else text[:MAX_CELL_CHARS]


def parse_workbook(data: bytes, ext: str) -> dict | None:
    """Parse .xlsx/.csv bytes → {"sheets": [{"name", "rows": [[...]]}]}.

    Returns None when the file cannot be parsed (upload must never fail
    because of preview extraction — same contract as text extraction).
    """
    try:
        if ext == ".csv":
            return {"sheets": [_parse_csv(data)]}
        if ext == ".xlsx":
            return {"sheets": _parse_xlsx(data)}
        if ext == ".xls":
            return {"sheets": _parse_legacy_xls(data)}
    except Exception:  # noqa: BLE001 — preview is best-effort
        return None
    return None


def _parse_csv(data: bytes) -> dict:
    text = data.decode("utf-8-sig", errors="replace")
    reader = csv.reader(io.StringIO(text))
    rows: list[list] = []
    for i, row in enumerate(reader):
        if i >= MAX_ROWS:
            break
        rows.append([_clean(v) for v in row[:MAX_COLS]])
    return {"name": "Sheet1", "rows": rows}


def _parse_xlsx(data: bytes) -> list[dict]:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    sheets: list[dict] = []
    try:
        for name in wb.sheetnames[:MAX_SHEETS]:
            ws = wb[name]
            rows: list[list] = []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i >= MAX_ROWS:
                    break
                rows.append([_clean(v) for v in row[:MAX_COLS]])
            sheets.append({"name": str(name)[:100], "rows": rows})
    finally:
        wb.close()
    return sheets


def _parse_legacy_xls(data: bytes) -> list[dict]:
    """Legacy .xls (BIFF) via xlrd — real rows, bounded like xlsx.

    Unparseable bytes → honest empty sheet (upload never fails).
    """
    try:
        import xlrd

        wb = xlrd.open_workbook(file_contents=data)
        sheets: list[dict] = []
        for s in wb.sheets()[:MAX_SHEETS]:
            rows = []
            for r in range(min(s.nrows, MAX_ROWS)):
                rows.append([
                    _clean(s.cell_value(r, c))
                    for c in range(min(s.ncols, MAX_COLS))
                ])
            sheets.append({"name": s.name or "Sheet1", "rows": rows})
        return sheets or [{"name": "Sheet1", "rows": [],
                           "note": "empty workbook"}]
    except Exception:  # noqa: BLE001 — preview is best-effort
        return [{"name": "Sheet1", "rows": [],
                 "note": "legacy .xls — preview unavailable"}]


def build_xlsx(sheets: list[tuple[str, list[list]]]) -> bytes:
    """Build a real .xlsx workbook from (sheet_name, rows) pairs."""
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets:
        ws = wb.create_sheet(title=str(name)[:31] or "Sheet")
        for row in rows:
            ws.append([_to_cell(v) for v in row])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_csv(rows: list[list]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    for row in rows:
        writer.writerow(["" if v is None else v for v in row])
    return buf.getvalue().encode("utf-8-sig")  # BOM so Excel reads Urdu/accents


def _to_cell(value: Any) -> Any:
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return str(value)
