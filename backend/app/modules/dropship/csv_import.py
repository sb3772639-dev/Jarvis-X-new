"""CSV import parsing for dropship products/suppliers.

Pure functions (no I/O, no DB) so every rule is unit-testable:
- required columns checked once, per-row errors carry the LINE number
- numbers must parse or the row is rejected with a clear message —
  never silently coerced to 0 (a wrong cost would corrupt margins)
- row cap prevents a pasted mega-file from flooding the org

Accepted columns (products):
    title (required), description, category, source, source_url,
    unit_cost_usd, shipping_usd, platform_fee_pct, ads_cost_usd,
    selling_price_usd
Accepted columns (suppliers):
    name (required), website, country, contact_email, lead_time_days,
    notes
"""
from __future__ import annotations

import csv
import io
from typing import Any

MAX_ROWS = 500
MAX_BYTES = 1_000_000  # 1 MB of CSV text

PRODUCT_REQUIRED = ("title",)
PRODUCT_NUMERIC = ("unit_cost_usd", "shipping_usd", "platform_fee_pct",
                   "ads_cost_usd", "selling_price_usd")
PRODUCT_TEXT = ("description", "category", "source", "source_url")
PRODUCT_MAX = {"title": 400, "description": 10_000, "category": 120,
               "source": 60, "source_url": 600}

SUPPLIER_REQUIRED = ("name",)
SUPPLIER_NUMERIC = ("lead_time_days",)
SUPPLIER_TEXT = ("website", "country", "contact_email", "notes")
SUPPLIER_MAX = {"name": 255, "website": 600, "country": 80,
                "contact_email": 320, "notes": 5000}


def _parse_row(row: dict[str, str], line: int, required: tuple[str, ...],
               numeric: tuple[str, ...], text: tuple[str, ...],
               limits: dict[str, int]) -> tuple[dict[str, Any] | None,
                                                str | None]:
    """Return (clean_row, None) or (None, error)."""
    clean: dict[str, Any] = {}
    for col in required:
        value = (row.get(col) or "").strip()
        if not value:
            return None, f"line {line}: required column '{col}' is empty"
        if len(value) > limits.get(col, 400):
            return None, (f"line {line}: '{col}' longer than "
                          f"{limits.get(col, 400)} chars")
        clean[col] = value
    for col in numeric:
        raw = (row.get(col) or "").strip()
        if raw == "":
            continue  # optional numeric left blank -> model default
        try:
            value = float(raw)
        except ValueError:
            return None, (f"line {line}: '{col}' value {raw!r} is not a "
                          "number")
        if value < 0:
            return None, f"line {line}: '{col}' cannot be negative"
        clean[col] = value
    for col in text:
        value = (row.get(col) or "").strip()
        if not value:
            continue
        if len(value) > limits.get(col, 5000):
            return None, (f"line {line}: '{col}' longer than "
                          f"{limits.get(col, 5000)} chars")
        clean[col] = value
    return clean, None


def _parse(text: str, required: tuple[str, ...], numeric: tuple[str, ...],
           text_cols: tuple[str, ...], limits: dict[str, int],
           what: str) -> dict[str, Any]:
    if not isinstance(text, str) or not text.strip():
        return {"rows": [], "errors": ["CSV text is empty"], "total": 0}
    if len(text.encode("utf-8", errors="ignore")) > MAX_BYTES:
        return {"rows": [],
                "errors": [f"CSV too large (max {MAX_BYTES} bytes)"],
                "total": 0}
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return {"rows": [], "errors": ["CSV has no header row"], "total": 0}
    headers = [h.strip() for h in reader.fieldnames if h]
    missing = [c for c in required if c not in headers]
    if missing:
        return {"rows": [],
                "errors": [f"missing required column(s): "
                           f"{', '.join(missing)}"],
                "total": 0}

    rows: list[dict[str, Any]] = []
    errors: list[str] = []
    seen: set[str] = set()
    line = 1  # header line
    for raw in reader:
        line += 1
        if len(rows) + len(errors) >= MAX_ROWS:
            errors.append(f"row cap reached ({MAX_ROWS}) — remaining rows "
                          "not read")
            break
        row = {(k.strip() if k else k): v for k, v in raw.items() if k}
        clean, err = _parse_row(row, line, required, numeric, text_cols,
                                limits)
        if err:
            errors.append(err)
            continue
        key = str(clean[required[0]]).strip().lower()
        if key in seen:
            errors.append(f"line {line}: duplicate {required[0]} "
                          f"{clean[required[0]]!r} in this file — skipped")
            continue
        seen.add(key)
        rows.append(clean)
    if not rows and not errors:
        errors.append("CSV had a header but no data rows")
    return {"rows": rows, "errors": errors, "total": line - 1,
            "what": what}


def parse_products_csv(text: str) -> dict[str, Any]:
    """Parse a product CSV into clean rows + per-line errors."""
    return _parse(text, PRODUCT_REQUIRED, PRODUCT_NUMERIC, PRODUCT_TEXT,
                  PRODUCT_MAX, "products")


def parse_suppliers_csv(text: str) -> dict[str, Any]:
    """Parse a supplier CSV into clean rows + per-line errors."""
    return _parse(text, SUPPLIER_REQUIRED, SUPPLIER_NUMERIC, SUPPLIER_TEXT,
                  SUPPLIER_MAX, "suppliers")
