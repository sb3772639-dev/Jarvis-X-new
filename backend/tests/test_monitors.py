"""Proactive monitors (spec §14) — uptime probes, change notifications,
RBAC, daily summary exactly-once.

Network is never touched: `probe` is monkeypatched everywhere except the
pure URL-validation test, and every created monitor is cleaned up so a
later scheduler tick cannot probe a leftover URL.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

UP = {"status": "up", "http_status": 200, "latency_ms": 42, "error": None}
DOWN = {"status": "down", "http_status": None, "latency_ms": None,
        "error": "ConnectError: refused"}


async def _org_id(client, owner) -> str:
    me = (await client.get("/api/v1/auth/me",
                           headers=owner["headers"])).json()
    return me["organization"]["id"]


async def _insert_monitor(org_id: str, *, last_checked_at=None,
                          last_status=None, notified=None,
                          url="https://example.com",
                          interval: int = 5) -> str:
    from app.core.database import SessionLocal
    from app.models.monitors import SiteMonitor

    mid = str(uuid.uuid4())
    async with SessionLocal() as db:
        db.add(SiteMonitor(
            id=mid, organization_id=org_id, name="Test site",
            url=url, interval_minutes=interval, enabled=True,
            last_checked_at=last_checked_at,
            last_status=last_status,
            last_notified_status=notified,
            created_at=datetime.now(timezone.utc),
        ))
        await db.commit()
    return mid


async def _cleanup_monitor(mid: str) -> None:
    from app.core.database import SessionLocal
    from app.models.monitors import SiteMonitor, SiteMonitorCheck
    from sqlalchemy import delete

    async with SessionLocal() as db:
        await db.execute(delete(SiteMonitorCheck).where(
            SiteMonitorCheck.monitor_id == mid))
        await db.execute(delete(SiteMonitor).where(SiteMonitor.id == mid))
        await db.commit()


# ------------------------------------------------------------------ probe
def test_probe_rejects_non_http_urls():
    from app.modules.monitors import probe

    import asyncio

    for bad in ("file:///C:/secret.txt", "ftp://x.com", "javascript:alert(1)",
                "", "notaurl"):
        result = asyncio.run(probe(bad))
        assert result["status"] == "error", bad
        assert "http" in result["error"]


async def test_probe_up_and_down_are_honest(monkeypatch):
    import httpx

    from app.modules import monitors

    class FakeResp:
        status_code = 200

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            return FakeResp()

    monkeypatch.setattr(httpx, "AsyncClient", FakeClient)
    result = await monitors.probe("https://example.com")
    assert result["status"] == "up"
    assert result["http_status"] == 200
    assert isinstance(result["latency_ms"], int)

    class BoomClient(FakeClient):
        async def get(self, url):
            raise ConnectionError("no route to host")

    monkeypatch.setattr(httpx, "AsyncClient", BoomClient)
    result = await monitors.probe("https://example.com")
    assert result["status"] == "down"          # honest, not "up"
    assert "ConnectionError" in result["error"]


# --------------------------------------------------------------- checker
async def test_check_due_monitors_updates_and_notifies_change(
        client, owner, monkeypatch):
    from app.modules import monitors

    org_id = await _org_id(client, owner)
    mid = await _insert_monitor(
        org_id,
        last_checked_at=datetime.now(timezone.utc) - timedelta(minutes=10),
        last_status="up", notified="up",
    )
    monkeypatch.setattr(monitors, "probe", _make_async(DOWN))
    try:
        ran = await monitors.check_due_monitors()
        assert ran >= 1

        from app.core.database import SessionLocal
        from app.models.monitors import SiteMonitor, SiteMonitorCheck
        from app.models.notifications import Notification

        async with SessionLocal() as db:
            m = await db.get(SiteMonitor, mid)
            assert m.last_status == "down"
            assert "refused" in (m.last_error or "")
            assert m.last_notified_status == "down"

            checks = list((await db.scalars(select(SiteMonitorCheck).where(
                SiteMonitorCheck.monitor_id == mid))).all())
            assert checks and checks[0].status == "down"

            notif = await db.scalar(select(Notification).where(
                Notification.organization_id == org_id,
                Notification.title.contains("DOWN"),
            ))
            assert notif is not None, "state change must notify"
            assert "example.com" in (notif.body or "")
    finally:
        await _cleanup_monitor(mid)


async def test_check_due_monitors_respects_interval(client, owner,
                                                    monkeypatch):
    """A monitor checked seconds ago must NOT be re-probed this tick."""
    from app.core.database import SessionLocal
    from app.models.monitors import SiteMonitor
    from app.modules import monitors

    org_id = await _org_id(client, owner)
    now = datetime.now(timezone.utc)
    mid = await _insert_monitor(org_id, last_checked_at=now,
                                last_status="up", notified="up")
    probed: list[str] = []

    async def spy(url):
        probed.append(url)
        return dict(UP)

    monkeypatch.setattr(monitors, "probe", spy)
    try:
        await monitors.check_due_monitors()
        # file order: no other monitors exist yet -> nothing may probe
        assert probed == [], f"fresh monitor got re-probed: {probed}"

        async with SessionLocal() as db:
            m = await db.get(SiteMonitor, mid)
        got = m.last_checked_at
        got = got if got.tzinfo else got.replace(tzinfo=timezone.utc)
        assert got == now, "last_checked_at must not advance when skipped"
    finally:
        await _cleanup_monitor(mid)


def _make_async(value):
    """probe stand-in: async fn returning a copy of `value`."""
    async def _inner(url):
        return dict(value)

    return _inner


# ------------------------------------------------------------------- API
async def test_api_create_list_delete_rbac(client, owner):
    from app.core.database import SessionLocal
    from app.models.monitors import SiteMonitor
    import uuid as _uuid

    suffix = _uuid.uuid4().hex[:8]
    h = owner["headers"]

    r = await client.post("/api/v1/monitors", json={
        "name": f"Site {suffix}",
        "url": f"https://example.com/{suffix}",
        "interval_minutes": 10,
    }, headers=h)
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["last_status"] is None     # never probed yet — honest

    r = await client.get("/api/v1/monitors", headers=h)
    assert r.status_code == 200
    assert any(m["id"] == created["id"] for m in r.json())

    r = await client.get(f"/api/v1/monitors/{created['id']}/checks",
                         headers=h)
    assert r.status_code == 200 and r.json() == []

    r = await client.delete(f"/api/v1/monitors/{created['id']}", headers=h)
    assert r.status_code == 200 and r.json()["deleted"] is True

    r = await client.get("/api/v1/monitors", headers=h)
    assert all(m["id"] != created["id"] for m in r.json())


async def test_api_rejects_bad_scheme(client, owner):
    r = await client.post("/api/v1/monitors", json={
        "name": "evil", "url": "file:///C:/Windows/System32/cmd.exe",
    }, headers=owner["headers"])
    assert r.status_code in (400, 422), r.text


async def test_api_viewer_cannot_mutate(client):
    import uuid as _uuid

    suffix = _uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"Mon {suffix}",
        "email": f"owner-{suffix}@example.com",
        "password": "Str0ng!Passw0rd", "full_name": "Owner",
    })
    owner_h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.post("/api/v1/orgs/members/invite", json={
        "email": f"viewer-{suffix}@example.com", "role": "viewer",
    }, headers=owner_h)
    r = await client.post("/api/v1/auth/accept-invite", json={
        "invite_token": r.json()["invite_token"],
        "password": "Str0ng!Passw0rd", "full_name": "Viewer",
    })
    viewer_h = {"Authorization": f"Bearer {r.json()['access_token']}"}

    r = await client.post("/api/v1/monitors", json={
        "name": "nope", "url": "https://example.com",
    }, headers=viewer_h)
    assert r.status_code == 403
    # viewing is fine for any signed-in member
    r = await client.get("/api/v1/monitors", headers=viewer_h)
    assert r.status_code == 200


async def test_manual_check_uses_same_probe(client, owner, monkeypatch):
    from app.modules import monitors

    org_id = await _org_id(client, owner)
    mid = await _insert_monitor(org_id)   # never checked -> manual works now
    monkeypatch.setattr(monitors, "probe", _make_async(UP))
    try:
        r = await client.post(f"/api/v1/monitors/{mid}/check",
                              headers=owner["headers"])
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["result"]["status"] == "up"
        assert body["monitor"]["last_status"] == "up"
        assert body["monitor"]["last_latency_ms"] == 42

        r = await client.get(f"/api/v1/monitors/{mid}/checks",
                             headers=owner["headers"])
        assert r.json()[0]["status"] == "up"
    finally:
        await _cleanup_monitor(mid)


# ---------------------------------------------------------- daily summary
async def test_daily_summary_sent_once_per_day(client, owner):
    from app.core.database import SessionLocal
    from app.models.monitors import DailySummaryLog
    from app.modules import monitors
    from app.models.notifications import Notification

    org_id = await _org_id(client, owner)
    # Force "after the summary hour" in ANY machine timezone.
    now = datetime.now().astimezone().replace(hour=23, minute=0, second=0,
                                              microsecond=0)

    sent = await monitors.send_daily_summaries(now=now)
    assert sent >= 1, "at least the owner org must get its summary"

    async with SessionLocal() as db:
        log = await db.get(DailySummaryLog,
                           {"organization_id": org_id, "day": now.date()})
        assert log is not None, "exactly-once log row must exist"

        notif = await db.scalar(select(Notification).where(
            Notification.organization_id == org_id,
            Notification.title.contains("Daily summary"),
        ))
        assert notif is not None
        # honest counts format: "Due today: N · Overdue: N ..."
        assert "Due today:" in (notif.body or "")
        assert "Pending approvals:" in (notif.body or "")

    # second run same day -> nothing new anywhere
    again = await monitors.send_daily_summaries(now=now)
    assert again == 0


async def test_daily_summary_waits_for_configured_hour():
    from app.modules import monitors

    early = datetime.now().astimezone().replace(hour=0, minute=0,
                                                second=0, microsecond=0)
    assert await monitors.send_daily_summaries(now=early) == 0
