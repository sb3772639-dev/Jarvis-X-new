"""Browser automation — honest status, URL safety, RBAC, emergency stop.

No test here needs a real network fetch: the Playwright runner is either
monkeypatched or (when chromium is actually installed) exercised against
example.com with a skip guard.
"""
from __future__ import annotations

import importlib.util
import uuid

from sqlalchemy import select

from app.core.audit import AuditLog
from app.modules import browser as browser_mod


async def _org_with_member(client, member_role: str) -> tuple[dict, dict]:
    suffix = uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"Brw {suffix}",
        "email": f"owner-{suffix}@example.com",
        "password": "Str0ng!Passw0rd",
        "full_name": "Owner",
    })
    assert r.status_code == 201, r.text
    owner_headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.post("/api/v1/orgs/members/invite", json={
        "email": f"member-{suffix}@example.com", "role": member_role,
    }, headers=owner_headers)
    assert r.status_code == 201, r.text
    r = await client.post("/api/v1/auth/accept-invite", json={
        "invite_token": r.json()["invite_token"],
        "password": "Str0ng!Passw0rd", "full_name": "Member",
    })
    assert r.status_code == 200, r.text
    return owner_headers, {"Authorization": f"Bearer {r.json()['access_token']}"}


# ----------------------------------------------------------------- status
def test_status_not_configured_honest(monkeypatch):
    monkeypatch.setattr(browser_mod, "playwright_installed", lambda: False)
    st = browser_mod.status()
    assert st["configured"] is False
    assert st["status"] == "not_configured"
    assert "pip install playwright" in st["hint"]
    assert "playwright install chromium" in st["hint"]


def test_status_ready_when_installed(monkeypatch):
    monkeypatch.setattr(browser_mod, "playwright_installed", lambda: True)
    st = browser_mod.status()
    assert st["configured"] is True
    assert st["status"] == "ready"
    assert st["hint"] is None


async def test_api_status_never_pretends(client):
    r = await client.get("/api/v1/browser/status")
    assert r.status_code in (200, 401)      # auth optional-ish: must not 500
    if r.status_code == 200:
        b = r.json()
        assert b["provider"] == "playwright_chromium"
        assert isinstance(b["configured"], bool)
        if not b["configured"]:
            assert b["hint"]


# ------------------------------------------------------------ URL safety
def test_validate_url_allows_http_https():
    assert browser_mod.validate_url("https://example.com/a?b=1") \
        == "https://example.com/a?b=1"
    assert browser_mod.validate_url("  http://example.com  ") \
        == "http://example.com"


def test_validate_url_rejects_dangerous_schemes():
    for bad in ("file:///C:/Windows/System32/cmd.exe",
                "javascript:alert(1)", "data:text/html,<script>",
                "ftp://x.com", "", "   ", "https://"):
        try:
            browser_mod.validate_url(bad)
        except ValueError:
            continue
        raise AssertionError(f"should have rejected: {bad!r}")


def test_validate_url_length_cap():
    try:
        browser_mod.validate_url("https://example.com/" + "a" * 3000)
    except ValueError:
        return
    raise AssertionError("over-long URL accepted")


# ------------------------------------------------------------- API paths
async def test_extract_not_configured_is_honest(client, owner, monkeypatch):
    monkeypatch.setattr(browser_mod, "playwright_installed", lambda: False)
    r = await client.post("/api/v1/browser/extract",
                          json={"url": "https://example.com"},
                          headers=owner["headers"])
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["status"] == "not_configured"
    assert "pip install playwright" in b["hint"]


async def test_extract_invalid_url_rejected_before_launch(client, owner,
                                                          monkeypatch):
    launched = []
    monkeypatch.setattr(browser_mod, "playwright_installed", lambda: True)

    async def spy(url):
        launched.append(url)
        return {"status": "ok"}

    monkeypatch.setattr(browser_mod, "extract_text", spy)
    r = await client.post("/api/v1/browser/extract",
                          json={"url": "file:///C:/secret.txt"},
                          headers=owner["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "invalid_url"
    assert launched == []                      # never reached the runner


async def test_viewer_cannot_run_browser_ops(client):
    _, viewer_h = await _org_with_member(client, "viewer")
    r = await client.post("/api/v1/browser/extract",
                          json={"url": "https://example.com"},
                          headers=viewer_h)
    assert r.status_code == 403


async def test_emergency_stop_blocks_and_is_honest(client, owner,
                                                   monkeypatch):
    me = (await client.get("/api/v1/auth/me",
                           headers=owner["headers"])).json()
    org_id = me["organization"]["id"]

    from app.core.database import SessionLocal
    from app.models.work import EmergencyStop

    async with SessionLocal() as db:
        db.add(EmergencyStop(organization_id=org_id, active=True))
        await db.commit()

    called = []

    async def spy(url):
        called.append(url)
        return {"status": "ok"}

    monkeypatch.setattr(browser_mod, "extract_text", spy)
    r = await client.post("/api/v1/browser/extract",
                          json={"url": "https://example.com"},
                          headers=owner["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "emergency_stop"
    assert called == []                        # op genuinely did not run

    async with SessionLocal() as db:           # cleanup for other tests
        stop = await db.get(EmergencyStop, org_id)
        if stop:
            stop.active = False
            await db.commit()


async def test_extract_ok_is_audited(client, owner, monkeypatch):
    async def fake_extract(url):
        return {"status": "ok", "url": url, "final_url": url,
                "title": "Fake", "http_status": 200,
                "text": "hello world", "truncated": False}

    monkeypatch.setattr(browser_mod, "extract_text", fake_extract)
    r = await client.post("/api/v1/browser/extract",
                          json={"url": "https://example.com"},
                          headers=owner["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "ok"
    assert r.json()["text"] == "hello world"

    me = (await client.get("/api/v1/auth/me",
                           headers=owner["headers"])).json()
    org_id = me["organization"]["id"]
    from app.core.database import SessionLocal

    async with SessionLocal() as db:
        row = await db.scalar(select(AuditLog).where(
            AuditLog.organization_id == org_id,
            AuditLog.action == "browser.extract"))
        assert row is not None                 # every op leaves a trail


# ---------------------------------------------------- real chromium (opt)
async def test_real_extract_example_com(client, owner):
    """E2E against example.com — only when playwright+chromium exist.

    Network-dependent by design: if the machine's connectivity is too
    slow to load example.com in the nav timeout, the test SKIPS with an
    honest reason instead of failing the deterministic suite.
    """
    if importlib.util.find_spec("playwright") is None:
        import pytest
        pytest.skip("playwright not installed")
    r = await client.post("/api/v1/browser/extract",
                          json={"url": "https://example.com"},
                          headers=owner["headers"])
    b = r.json()
    if b.get("status") == "failed" and "Executable" in str(b.get("error")):
        import pytest
        pytest.skip("chromium binary not installed yet")
    if b.get("status") == "failed" and "Timeout" in str(b.get("error")):
        import pytest
        pytest.skip(f"example.com too slow right now (network E2E): "
                    f"{b.get('error')}")
    assert b["status"] == "ok", b
    assert "Example" in b["title"] or "example" in b["text"].lower()
    assert b["http_status"] == 200
