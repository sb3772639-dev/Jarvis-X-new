"""Workflow scheduler — due-logic unit tests + execution via API."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.core.scheduler import _extract_steps, is_due


# ------------------------------------------------------------------ due logic
def test_interval_due_first_run():
    assert is_due({"interval_minutes": 30}, None) is True


def test_interval_not_due_before_window():
    now = datetime.now(timezone.utc)
    last = now - timedelta(minutes=10)
    assert is_due({"interval_minutes": 30}, last, now=now) is False


def test_interval_due_after_window():
    now = datetime.now(timezone.utc)
    last = now - timedelta(minutes=45)
    assert is_due({"interval_minutes": 30}, last, now=now) is True


def test_interval_invalid_never_due():
    assert is_due({"interval_minutes": "abc"}, None) is False
    assert is_due({"interval_minutes": 0}, None) is False


def test_daily_not_due_before_time():
    # 00:00 tomorrow-ish: pick a time guaranteed to be in the future today
    now = datetime.now(timezone.utc).astimezone().replace(
        hour=23, minute=59, second=0, microsecond=0)
    assert is_due({"daily_at": "12:00"}, None, now=now) is True  # 12:00 < 23:59
    early = now.replace(hour=0, minute=0)
    assert is_due({"daily_at": "12:00"}, None, now=early) is False


def test_daily_runs_once_per_day():
    now = datetime.now(timezone.utc).astimezone().replace(
        hour=10, minute=0, second=0, microsecond=0)
    # already ran today at 09:00 -> not due
    last = now.replace(hour=9, minute=0)
    assert is_due({"daily_at": "09:00"}, last, now=now) is False
    # last run was yesterday -> due
    yesterday = now - timedelta(days=1)
    assert is_due({"daily_at": "09:00"}, yesterday, now=now) is True


def test_daily_with_days_filter():
    # Find a weekday and a weekend day for the filter
    now = datetime.now(timezone.utc).astimezone().replace(
        hour=10, minute=0, second=0, microsecond=0)
    monday = now + timedelta(days=(0 - now.weekday()) % 7 or 7)
    monday = monday.replace(hour=10, minute=0)
    saturday = now + timedelta(days=(5 - now.weekday()) % 7 or 7)
    saturday = saturday.replace(hour=10, minute=0)
    # only Mondays
    assert is_due({"daily_at": "09:00", "days": [0]}, None, now=monday) is True
    assert is_due({"daily_at": "09:00", "days": [0]}, None, now=saturday) is False


def test_no_schedule_never_due():
    assert is_due({}, None) is False
    assert is_due({"daily_at": "nonsense"}, None) is False


def test_extract_steps_formats():
    assert _extract_steps({"steps": [{"goal": "a"}, {"goal": ""}]}) == [{"goal": "a"}]
    assert _extract_steps({"goal": "single"}) == [{"goal": "single"}]
    assert _extract_steps({}) == []
    assert _extract_steps("not a dict") == []


# ------------------------------------------------------------------ execution
async def test_run_workflow_now_endpoint(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/work/workflows", headers=h, json={
        "name": "Daily report",
        "trigger_type": "schedule",
        "trigger_config": {"daily_at": "09:00"},
        "definition": {"steps": [{"goal": "show company overview"}]},
    })
    assert r.status_code == 201, r.text
    wf_id = r.json()["id"]

    r = await client.post(f"/api/v1/work/workflows/{wf_id}/run", headers=h)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] in ("completed", "partial", "failed")
    assert data["run_count"] == 1
    assert data["last_run_at"] is not None

    # list shows the recorded run
    r = await client.get("/api/v1/work/workflows", headers=h)
    wf = next(w for w in r.json() if w["id"] == wf_id)
    assert wf["run_count"] == 1
    assert wf["last_status"] == data["status"]


async def test_run_workflow_requires_permission(client):
    import uuid

    suffix = uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"SchedRBAC {suffix}",
        "email": f"owner-{suffix}@example.com",
        "password": "Str0ng!Passw0rd",
        "full_name": "Owner",
    })
    assert r.status_code == 201, r.text
    owner_h = {"Authorization": f"Bearer {r.json()['access_token']}"}

    r = await client.post("/api/v1/work/workflows", headers=owner_h, json={
        "name": "Guarded",
        "trigger_type": "manual",
        "trigger_config": {},
        "definition": {"goal": "show company overview"},
    })
    assert r.status_code == 201, r.text
    wf_id = r.json()["id"]

    # invite a viewer into the same org
    r = await client.post("/api/v1/orgs/members/invite", json={
        "email": f"viewer-{suffix}@example.com", "role": "viewer",
    }, headers=owner_h)
    assert r.status_code == 201, r.text
    r = await client.post("/api/v1/auth/accept-invite", json={
        "invite_token": r.json()["invite_token"],
        "password": "Str0ng!Passw0rd",
        "full_name": "Viewer",
    })
    assert r.status_code == 200, r.text
    viewer_h = {"Authorization": f"Bearer {r.json()['access_token']}"}

    r = await client.post(f"/api/v1/work/workflows/{wf_id}/run", headers=viewer_h)
    assert r.status_code == 403


async def test_scheduler_tick_runs_due_workflow(client, owner):
    """End-to-end: an active interval workflow is picked up by tick()."""
    from app.core.scheduler import tick

    h = owner["headers"]
    r = await client.post("/api/v1/work/workflows", headers=h, json={
        "name": "Tick test",
        "trigger_type": "schedule",
        "trigger_config": {"interval_minutes": 5},  # never ran -> due
        "definition": {"goal": "show company overview"},
    })
    assert r.status_code == 201, r.text
    wf_id = r.json()["id"]

    # activate it (create defaults to is_active=False)
    r = await client.post(f"/api/v1/work/workflows/{wf_id}/toggle", headers=h)
    assert r.json()["is_active"] is True

    started = await tick()
    assert started >= 1

    r = await client.get("/api/v1/work/workflows", headers=h)
    wf = next(w for w in r.json() if w["id"] == wf_id)
    assert wf["run_count"] == 1
    assert wf["last_run_at"] is not None

    # second tick: interval not elapsed -> no re-run
    started = await tick()
    r = await client.get("/api/v1/work/workflows", headers=h)
    wf2 = next(w for w in r.json() if w["id"] == wf_id)
    assert wf2["run_count"] == 1


async def test_scheduler_tick_respects_inactive_and_manual(client, owner):
    from app.core.scheduler import tick

    h = owner["headers"]
    r = await client.post("/api/v1/work/workflows", headers=h, json={
        "name": "Manual only",
        "trigger_type": "manual",
        "trigger_config": {},
        "definition": {"goal": "show company overview"},
    })
    manual_id = r.json()["id"]
    r = await client.post("/api/v1/work/workflows", headers=h, json={
        "name": "Inactive schedule",
        "trigger_type": "schedule",
        "trigger_config": {"interval_minutes": 5},
        "definition": {"goal": "show company overview"},
    })
    inactive_id = r.json()["id"]

    await tick()

    r = await client.get("/api/v1/work/workflows", headers=h)
    rows = {w["id"]: w for w in r.json()}
    assert rows[manual_id]["run_count"] == 0
    assert rows[inactive_id]["run_count"] == 0  # not activated


async def test_scheduler_emergency_stop_blocks_run(client, owner, monkeypatch):
    """Emergency stop halts scheduled execution (status=stopped, no agent run)."""
    from app.core.scheduler import run_workflow

    h = owner["headers"]
    r = await client.post("/api/v1/work/workflows", headers=h, json={
        "name": "Stopped workflow",
        "trigger_type": "schedule",
        "trigger_config": {"interval_minutes": 5},
        "definition": {"goal": "show company overview"},
    })
    wf_id = r.json()["id"]

    from app.core.database import SessionLocal
    from app.models.work import EmergencyStop, Workflow
    from sqlalchemy import select

    async with SessionLocal() as db:
        wf = await db.scalar(select(Workflow).where(Workflow.id == wf_id))
        org_id = wf.organization_id
        db.add(EmergencyStop(
            organization_id=org_id, active=True,
            reason="test", activated_at=datetime.now(timezone.utc)))
        await db.commit()

        status = await run_workflow(db, wf)
        assert status == "stopped"
        assert wf.last_status == "stopped"
        assert wf.run_count == 0  # stopped runs don't count as executed

    # cleanup stop so other tests in this org are unaffected
    async with SessionLocal() as db:
        stop = await db.get(EmergencyStop, org_id)
        if stop:
            stop.active = False
            await db.commit()


async def test_scheduler_tick_includes_dropship_automation(monkeypatch):
    """tick() must invoke the dropship automation job (research refresh /
    Shopify sync / order digest) — the user's 'JARVIS does it for me'
    pipeline — and survive its absence of keys as an honest no-op."""
    called = {}

    async def fake_dropship_tick(now=None):
        called["ran"] = True
        return {"at": "test", "research_refreshed": 0,
                "shopify": {"status": "not_configured"},
                "digests": 0}

    monkeypatch.setattr("app.modules.dropship.automation.run_dropship_tick",
                        fake_dropship_tick)
    from app.core.scheduler import tick

    await tick()
    assert called.get("ran") is True
