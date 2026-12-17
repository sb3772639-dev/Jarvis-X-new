"""Job tracker (spec Part 10) + Computer Control catalog + voice audit text.

Covers:
- CRUD flow, status enum, URL validation, org scoping, viewer RBAC
- AI CV-match scoring: real answer saved, junk answer = honest 422 with
  match_score left NULL (never a made-up number)
- DESKTOP_ACTION_CATALOG parity with desktop/agent.py ACTIONS (a drift
  between the dashboard catalog and what the agent can really do fails
  here)
- voice-command audit detail now carries text + reply (Voice page data)
"""
from __future__ import annotations

import re
from pathlib import Path

DESKTOP_AGENT = Path(__file__).resolve().parents[2] / "desktop" / "agent.py"


async def _create(client, owner, **kw):
    r = await client.post("/api/v1/jobs", json=kw, headers=owner["headers"])
    assert r.status_code == 201, r.text
    return r.json()


async def test_job_crud_flow(client, owner):
    h = owner["headers"]

    job = await _create(
        client, owner,
        title="Full Stack Developer", company="Acme Corp",
        url="https://example.com/jobs/1", location="Remote",
        source="pasted",
    )
    assert job["status"] == "saved"
    assert job["match_score"] is None, "unsaved score must be NULL, not 0"

    r = await client.get("/api/v1/jobs", headers=h)
    assert r.status_code == 200, r.text
    data = r.json()
    assert any(j["id"] == job["id"] for j in data["items"])
    assert "saved" in data["statuses"]
    # honest capability flags — the page shows BLOCKED badges from these
    assert data["auto_search"] is False and data["auto_apply"] is False

    r = await client.patch(f"/api/v1/jobs/{job['id']}",
                           json={"status": "applied"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "applied"

    r = await client.get("/api/v1/jobs?status=applied", headers=h)
    assert r.json()["items"][0]["id"] == job["id"]
    r = await client.get("/api/v1/jobs?status=interview", headers=h)
    assert r.json()["items"] == []

    r = await client.delete(f"/api/v1/jobs/{job['id']}", headers=h)
    assert r.status_code == 200, r.text
    r = await client.patch(f"/api/v1/jobs/{job['id']}",
                           json={"status": "saved"}, headers=h)
    assert r.status_code == 404


async def test_job_rejects_bad_status_and_url(client, owner):
    h = owner["headers"]
    job = await _create(client, owner, title="QA Engineer")

    r = await client.patch(f"/api/v1/jobs/{job['id']}",
                           json={"status": "definitely_not_real"}, headers=h)
    assert r.status_code == 422, r.text
    assert "Unknown status" in r.json()["detail"]

    r = await client.post("/api/v1/jobs",
                          json={"title": "Bad URL", "url": "ftp://x.com"},
                          headers=h)
    assert r.status_code == 422, r.text

    r = await client.get("/api/v1/jobs?status=nope", headers=h)
    assert r.status_code == 422, r.text

    await client.delete(f"/api/v1/jobs/{job['id']}", headers=h)


async def test_viewer_can_read_but_not_create(client):
    """task.view sees the tracker; task.create is required to add."""
    import uuid as _uuid

    suffix = _uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"Jobs {suffix}",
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

    r = await client.post("/api/v1/jobs",
                          json={"title": "nope"}, headers=viewer_h)
    assert r.status_code == 403
    r = await client.get("/api/v1/jobs", headers=viewer_h)
    assert r.status_code == 200, r.text


async def test_score_saves_real_ai_answer(client, owner, monkeypatch):
    h = owner["headers"]
    job = await _create(client, owner, title="Next.js Developer")

    class _FakeResult:
        text = '{"score": 81, "notes": "Strong React/Next match; gap: DevOps."}'
        provider = "gemini"
        model = "fake-test-model"

    async def _fake(messages, **kwargs):
        return _FakeResult()

    monkeypatch.setattr("app.modules.ai.providers.complete_with_fallback",
                        _fake)
    r = await client.post(f"/api/v1/jobs/{job['id']}/score", json={
        "job_text": "We need a Next.js developer with React and APIs.",
        "profile_text": "Full Stack: React.js, Next.js, APIs, AI agents.",
    }, headers=h)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["match_score"] == 81
    assert "DevOps" in data["match_notes"]
    assert data["provider"] == "gemini"

    r = await client.get("/api/v1/jobs", headers=h)
    row = next(j for j in r.json()["items"] if j["id"] == job["id"])
    assert row["match_score"] == 81

    await client.delete(f"/api/v1/jobs/{job['id']}", headers=h)


async def test_score_junk_answer_is_honest_422(client, owner, monkeypatch):
    """No JSON in the AI answer -> 422 and the score stays NULL."""
    h = owner["headers"]
    job = await _create(client, owner, title="Backend Developer")

    class _FakeResult:
        text = "Sorry, I cannot score that."
        provider = "offline"
        model = None

    async def _fake(messages, **kwargs):
        return _FakeResult()

    monkeypatch.setattr("app.modules.ai.providers.complete_with_fallback",
                        _fake)
    r = await client.post(f"/api/v1/jobs/{job['id']}/score", json={
        "job_text": "Backend engineer needed for Python APIs and SQL.",
        "profile_text": "Python, FastAPI, SQLAlchemy, background tasks.",
    }, headers=h)
    assert r.status_code == 422, r.text
    assert "no usable answer" in r.json()["detail"]

    r = await client.get("/api/v1/jobs", headers=h)
    row = next(j for j in r.json()["items"] if j["id"] == job["id"])
    assert row["match_score"] is None, "junk answer must not become a score"

    await client.delete(f"/api/v1/jobs/{job['id']}", headers=h)


async def test_score_rejects_out_of_range_and_short_profile(client, owner,
                                                            monkeypatch):
    h = owner["headers"]
    job = await _create(client, owner, title="Data Engineer")

    class _FakeResult:
        text = '{"score": 950, "notes": "x"}'
        provider = "offline"
        model = None

    async def _fake(messages, **kwargs):
        return _FakeResult()

    monkeypatch.setattr("app.modules.ai.providers.complete_with_fallback",
                        _fake)
    r = await client.post(f"/api/v1/jobs/{job['id']}/score", json={
        "job_text": "Data engineer with Python and warehouse skills.",
        "profile_text": "Python, SQL, ETL pipelines experience.",
    }, headers=h)
    assert r.status_code == 422, r.text
    assert "0-100" in r.json()["detail"]

    # pydantic-level guard: no profile, no score call
    r = await client.post(f"/api/v1/jobs/{job['id']}/score", json={
        "job_text": "Data engineer with Python and warehouse skills here.",
        "profile_text": "short",
    }, headers=h)
    assert r.status_code == 422, r.text

    await client.delete(f"/api/v1/jobs/{job['id']}", headers=h)


def test_desktop_action_catalog_matches_agent_py():
    """The dashboard catalog must never drift from the real ACTIONS dict."""
    src = DESKTOP_AGENT.read_text(encoding="utf-8")
    m = re.search(r"^ACTIONS\s*=\s*\{(.*?)^\}", src, flags=re.S | re.M)
    assert m, "ACTIONS dict not found in desktop/agent.py"
    real = set(re.findall(r'"([a-z_]+)":', m.group(1)))

    from app.api.v1.agents import DESKTOP_ACTION_CATALOG

    cataloged = set(DESKTOP_ACTION_CATALOG)
    assert real == cataloged, (
        f"missing from catalog: {sorted(real - cataloged)}; "
        f"stale in catalog: {sorted(cataloged - real)}")


async def test_desktop_actions_endpoint_is_org_scoped_and_honest(client,
                                                                 owner):
    r = await client.get("/api/v1/agents/desktop-actions",
                         headers=owner["headers"])
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data["actions"]) == 23
    assert data["requires_approval"] is True
    assert data["local_policy_can_deny"] is True
    names = {item["action"] for item in data["actions"]}
    assert {"preview_organize_files", "organize_files", "list_windows",
            "focus_window", "minimize_window", "maximize_window",
            "close_window"} <= names
    # unauthenticated callers get nothing
    r = await client.get("/api/v1/agents/desktop-actions")
    assert r.status_code == 401


async def test_voice_audit_carries_text_and_reply(client, owner):
    """The Voice Assistant page reads agent.voice_command audit rows —
    they must include what was said and what JARVIS answered."""
    org = await client.get("/api/v1/orgs/current", headers=owner["headers"])
    org_id = org.json()["id"]

    from datetime import timedelta

    from app.core.security import create_token
    token = create_token("desktop-agent", "desktop",
                         timedelta(days=30), org_id=org_id)

    r = await client.post("/api/v1/agents/voice-command",
                          json={"text": "show company overview"},
                          headers={"X-Agent-Token": token})
    assert r.status_code == 200, r.text
    assert r.json()["reply"]

    r = await client.get(
        "/api/v1/security/audit-logs?action=agent.voice_command&limit=50",
        headers=owner["headers"])
    assert r.status_code == 200, r.text

    import json as _json

    def _detail(item):
        d = item.get("detail")
        if isinstance(d, str) and d:
            try:
                d = _json.loads(d)
            except _json.JSONDecodeError:
                return {}
        return d or {}

    rows = [i for i in r.json()["items"]
            if _detail(i).get("text") == "show company overview"]
    assert rows, "voice audit row with the spoken text not found"
    detail = _detail(rows[0])
    assert detail["reply"], "audit must store the reply for the Voice page"
    assert detail["status"]
