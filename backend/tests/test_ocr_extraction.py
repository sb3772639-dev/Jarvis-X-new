"""Text extraction completeness — OCR + pypdf + legacy formats.

Ye tests imandari ke contract par hain: koi bhi extraction fail ho, upload
KABHI fail nahi hona chahiye — aur OCR wali files content-search me aani
chahiye (warna scanned files File Room me "khatam" hain).
"""
from __future__ import annotations

import io

from PIL import Image, ImageDraw

from app.api.v1 import documents as documents_api

OCR_PHRASE = "QUARTERLY REVENUE TWELVE MILLION RUPEES"


def _text_image(text: str, fmt: str = "PNG") -> bytes:
    """Synthetic but real: white image with black text (OCR-readable)."""
    img = Image.new("RGB", (760, 160), "white")
    d = ImageDraw.Draw(img)
    d.text((24, 60), text, fill="black")
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


async def test_image_upload_ocr_makes_it_searchable(client, owner):
    """PNG upload -> OCR -> extracted_text -> content search me dikhe."""
    h = owner["headers"]
    png = _text_image(OCR_PHRASE)
    r = await client.post(
        "/api/v1/documents", headers=h,
        files={"file": ("ocr-note.png", io.BytesIO(png), "image/png")})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["has_text"] is True, doc

    # filename me "REVENUE" nahi hai — sirf OCR text se match hona chahiye
    r = await client.get("/api/v1/documents", params={"q": "REVENUE"},
                         headers=h)
    assert r.status_code == 200, r.text
    names = [d["name"] for d in r.json()]
    assert "ocr-note.png" in names, names


async def test_scanned_pdf_ocr_extraction(client, owner):
    """Image-only (scanned) PDF -> pypdf khaali deta hai -> OCR se text."""
    h = owner["headers"]
    pdf = _text_image("MEETING MINUTES APPROVED BUDGET FIFTY LAKH",
                      fmt="PDF")
    r = await client.post(
        "/api/v1/documents", headers=h,
        files={"file": ("scanned-minutes.pdf", io.BytesIO(pdf),
                        "application/pdf")})
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["has_text"] is True, doc

    r = await client.get("/api/v1/documents", params={"q": "BUDGET"},
                         headers=h)
    names = [d["name"] for d in r.json()]
    assert "scanned-minutes.pdf" in names, names


async def test_ocr_engine_failure_never_breaks_upload(client, owner,
                                                      monkeypatch):
    """OCR engine fail ho toh honest has_text=False, upload phir bhi 201."""
    def _boom():
        raise RuntimeError("no OCR engine in this environment")

    monkeypatch.setattr(documents_api, "_get_ocr_engine", _boom)

    h = owner["headers"]
    png = _text_image("WILL NOT BE READABLE")
    r = await client.post(
        "/api/v1/documents", headers=h,
        files={"file": ("no-engine.png", io.BytesIO(png), "image/png")})
    assert r.status_code == 201, r.text
    assert r.json()["has_text"] is False, r.json()


def test_legacy_doc_string_recovery():
    """Word97 .doc binary se best-effort text recovery (heuristic)."""
    ascii_run = b"Annual report for the fiscal year"
    utf16_run = "Revenue grew by eighteen percent".encode("utf-16-le")
    data = b"\xd0\xcf\x11\xe0 fake ole header \x00\x00" + ascii_run + \
        b"\x00\x00\x00" + utf16_run + b"\x00\x00"
    out = documents_api._extract_text("old-report.doc", data)
    assert out is not None
    assert "Annual report" in out
    assert "Revenue grew" in out


def test_xls_garbage_upload_stays_honorable():
    """Corrupt .doc/.xls -> extraction None (upload contract: never raise)."""
    assert documents_api._extract_text("junk.xls", b"not an ole file") is None
    assert documents_api._extract_text("junk.doc", b"\x00\x01\x02") is None
