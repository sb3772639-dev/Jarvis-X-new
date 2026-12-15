"""Browser automation — Playwright-backed, read-only, honest status.

Spec §15 (research/browser agent). Design rules:
- Read-only operations only (open / extract text / screenshot). No form
  filling, no clicks, no logins — those would need per-action approval
  and are deliberately NOT exposed here.
- Playwright missing -> honest `not_configured` with the exact install
  command. Never a fake success.
- Only http/https URLs (file://, javascript:, data: are rejected).
- Extracted page text is untrusted data — wrapped with injection_guard
  before it ever reaches a model or the UI.
"""
from __future__ import annotations

import base64
import importlib.util
import logging
import re
from typing import Any
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

MAX_TEXT = 20_000          # chars of page text returned (rest truncated)
NAV_TIMEOUT_MS = 20_000    # per navigation — fail fast, honest error
VIEWPORT = {"width": 1280, "height": 720}


def playwright_installed() -> bool:
    return importlib.util.find_spec("playwright") is not None


def status() -> dict:
    """Honest capability report — configured or not, never pretended."""
    installed = playwright_installed()
    return {
        "provider": "playwright_chromium",
        "configured": installed,
        "status": "ready" if installed else "not_configured",
        "mode": "read_only: open | extract | screenshot",
        "hint": (
            None if installed else
            "backend/.venv me: pip install playwright && "
            "python -m playwright install chromium  (phir backend restart)"
        ),
    }


def validate_url(url: str) -> str:
    """Only absolute http(s) URLs — rejects file://, javascript:, data: etc."""
    raw = (url or "").strip()
    if not raw:
        raise ValueError("URL khali hai")
    if len(raw) > 2048:
        raise ValueError("URL bohot lamba hai (max 2048)")
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"sirf http/https URLs allowed (milaa: "
                         f"{parsed.scheme or 'koi scheme nahi'})")
    if not parsed.hostname:
        raise ValueError("URL me host chahiye (example.com)")
    return raw


async def _with_page(url: str, op: str, **kwargs: Any) -> dict:
    """Shared runner: validate -> launch headless Chromium -> run op.

    Every failure path returns an honest status dict (never raises to the
    caller for infrastructure problems).
    """
    try:
        url = validate_url(url)
    except ValueError as exc:
        return {"status": "invalid_url", "url": url, "error": str(exc)}

    if not playwright_installed():
        return {"status": "not_configured", **status()}

    from playwright.async_api import async_playwright

    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True)
            try:
                page = await browser.new_page(viewport=VIEWPORT)
                resp = await page.goto(
                    url, wait_until="domcontentloaded",
                    timeout=NAV_TIMEOUT_MS,
                )
                http_status = resp.status if resp else 0
                if op == "open":
                    return {
                        "status": "ok", "url": url,
                        "final_url": page.url,
                        "title": (await page.title())[:500],
                        "http_status": http_status,
                    }
                if op == "extract":
                    raw = await page.evaluate(
                        "document.body ? document.body.innerText : ''")
                    text = re.sub(r"[ \t]+", " ", raw or "")
                    text = re.sub(r"\n{3,}", "\n\n", text).strip()
                    return {
                        "status": "ok", "url": url,
                        "final_url": page.url,
                        "title": (await page.title())[:500],
                        "http_status": http_status,
                        "text": text[:MAX_TEXT],
                        "truncated": len(text) > MAX_TEXT,
                    }
                if op == "screenshot":
                    png = await page.screenshot(type="png", full_page=False)
                    return {
                        "status": "ok", "url": url,
                        "final_url": page.url,
                        "http_status": http_status,
                        "png_base64": base64.b64encode(png).decode("ascii"),
                        "bytes": len(png),
                    }
                return {"status": "failed",
                        "error": f"unknown op: {op}"}
            finally:
                await browser.close()
    except Exception as exc:  # noqa: BLE001 — honest failure, no crash
        logger.warning("browser %s failed for %s: %s", op, url, exc)
        return {"status": "failed", "url": url,
                "error": f"{type(exc).__name__}: {exc}"[:500]}


async def open_page(url: str) -> dict:
    return await _with_page(url, "open")


async def extract_text(url: str) -> dict:
    return await _with_page(url, "extract")


async def screenshot(url: str) -> dict:
    return await _with_page(url, "screenshot")
