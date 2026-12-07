"""Security — audit logs, emergency stop, posture, rate limiting."""
from __future__ import annotations

import uuid


async def test_audit_logs_recorded(client, owner):
    h = owner["headers"]
    await client.post("/api/v1/work/tasks", json={"title": "audited task"}, headers=h)
    await client.post("/api/v1/crm/leads", json={"name": "audited lead"}, headers=h)

    r = await client.get("/api/v1/security/audit-logs", headers=h)
    assert r.status_code == 200
    actions = {i["action"] for i in r.json()["items"]}
    assert "task.create" in actions
    assert "crm.lead.create" in actions
    assert "auth.register" in actions

    # filtered query works
    r = await client.get("/api/v1/security/audit-logs?action=task.create", headers=h)
    assert all(i["action"] == "task.create" for i in r.json()["items"])


async def test_audit_logs_isolated(client, owner):
    h = owner["headers"]
    await client.post("/api/v1/work/tasks", json={"title": "private audit"}, headers=h)

    suffix = uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"Rival {suffix}",
        "email": f"rival-{suffix}@example.com",
        "password": "Str0ng!Passw0rd",
        "full_name": "Rival",
    })
    h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.get("/api/v1/security/audit-logs", headers=h2)
    for item in r.json()["items"]:
        assert "private audit" not in (item.get("detail") or "")


async def test_emergency_stop_blocks_agent(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/agents/emergency-stop",
                          json={"active": True, "reason": "drill"}, headers=h)
    assert r.status_code == 200
    assert r.json()["active"] is True

    r = await client.post("/api/v1/agents/run", json={
        "goal": "create a task while stopped",
    }, headers=h)
    assert r.status_code == 201
    data = r.json()
    assert data["status"] == "stopped"
    assert "Emergency stop" in data["result"] or "emergency" in data["result"].lower()

    # verify no task was created
    r = await client.get("/api/v1/work/tasks", headers=h)
    assert not any("stopped" in t["title"] for t in r.json()["items"])

    # deactivate and retry
    r = await client.post("/api/v1/agents/emergency-stop",
                          json={"active": False, "reason": "drill over"}, headers=h)
    assert r.json()["active"] is False

    r = await client.post("/api/v1/agents/run", json={
        "goal": "create a task after restart",
    }, headers=h)
    assert r.json()["status"] in ("completed", "blocked_approval")


async def test_security_posture(client, owner):
    h = owner["headers"]
    r = await client.get("/api/v1/security/posture", headers=h)
    assert r.status_code == 200
    data = r.json()
    assert data["mfa"]["total_members"] >= 1
    assert data["emergency_stop_active"] is False
    assert isinstance(data["recommendations"], list)


async def test_auth_rate_limit(client, monkeypatch):
    """Brute-force protection: >N login attempts/minute → 429."""
    from app.core.config import settings
    from app.core import ratelimit

    monkeypatch.setattr(settings, "auth_rate_limit_per_minute", 10)
    ratelimit.reset()
    email = f"rl-{uuid.uuid4().hex[:8]}@example.com"
    codes = []
    try:
        for _ in range(14):
            r = await client.post("/api/v1/auth/login", json={
                "email": email, "password": "WrongPassw0rd!",
            })
            codes.append(r.status_code)
    finally:
        ratelimit.reset()
        monkeypatch.setattr(settings, "auth_rate_limit_per_minute", 1000000)
    assert 429 in codes, f"expected rate limiting, got {codes}"


async def test_security_headers(client):
    r = await client.get("/api/v1/health")
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    assert r.headers.get("X-Frame-Options") == "DENY"
    assert r.headers.get("X-Request-ID")
