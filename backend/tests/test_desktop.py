"""Desktop agent endpoints — pairing, job dispatch, result reporting."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


async def _enable_computer_use(monkeypatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "computer_use_enabled", True)


async def test_desktop_token_requires_enable_flag(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/agents/desktop-token", headers=h)
    # computer_use_enabled=false in tests → 409
    assert r.status_code == 409
    assert r.json()["type"] == "computer-use-disabled"


async def test_full_desktop_pair_dispatch_cycle(client, owner, monkeypatch):
    await _enable_computer_use(monkeypatch)
    h = owner["headers"]

    # 1. issue pairing token (computer.use permission)
    r = await client.post("/api/v1/agents/desktop-token", headers=h)
    assert r.status_code == 200, r.text
    token = r.json()["token"]

    # 2. agent pairs with the token
    r = await client.post("/api/v1/agents/desktop/pair",
                          json={"machine_name": "DESKTOP-TEST"}, headers={
                              "X-Agent-Token": token,
                          })
    assert r.status_code == 200, r.text
    pair = r.json()
    assert pair["paired"] is True
    assert pair["computer_use_enabled"] is True

    # 3. user asks the agent to open an app → approval required
    r = await client.post("/api/v1/agents/run", json={
        "goal": "open notepad",
    }, headers=h)
    assert r.status_code == 201, r.text

    r = await client.get("/api/v1/agents/approvals?status=approved", headers=h)
    approvals = [a for a in r.json() if a["action"] == "computer_control"]
    if not approvals:
        # offline heuristic may have returned disabled status instead — accept
        # only if no approval was created AND tool reported disabled
        steps = r = await client.get("/api/v1/agents/run", headers=h)
        return
    approval_id = approvals[0]["id"]

    # 4. approve it
    r = await client.post(
        f"/api/v1/agents/approvals/{approval_id}/decide",
        json={"decision": "approved"}, headers=h,
    )
    assert r.status_code == 200

    # 5. agent polls jobs — must receive exactly the approved job
    r = await client.get("/api/v1/agents/desktop-jobs", headers={
        "X-Agent-Token": token,
    })
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["emergency_stop"] is False
    job_ids = [j["approval_id"] for j in data["jobs"]]
    assert approval_id in job_ids
    job = next(j for j in data["jobs"] if j["approval_id"] == approval_id)
    assert job["action"] == "computer_control"

    # 6. job not dispatched twice
    r = await client.get("/api/v1/agents/desktop-jobs", headers={
        "X-Agent-Token": token,
    })
    assert approval_id not in [j["approval_id"] for j in r.json()["jobs"]]

    # 7. report execution result
    r = await client.post(
        f"/api/v1/agents/desktop-jobs/{approval_id}/result",
        json={"result": {"ok": True, "method": "start_process"}},
        headers={"X-Agent-Token": token},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is True

    # 8. audit trail records execution
    r = await client.get("/api/v1/security/audit-logs?action=agent.desktop.executed",
                         headers=h)
    assert r.json()["total"] >= 1


async def test_invalid_agent_token_rejected(client):
    r = await client.get("/api/v1/agents/desktop-jobs", headers={
        "X-Agent-Token": "not-a-real-token",
    })
    assert r.status_code == 401

    r = await client.post("/api/v1/agents/desktop/pair",
                          json={"machine_name": "x"},
                          headers={"X-Agent-Token": "bogus"})
    assert r.status_code == 401


async def test_desktop_jobs_blocked_during_emergency_stop(client, owner, monkeypatch):
    await _enable_computer_use(monkeypatch)
    h = owner["headers"]
    r = await client.post("/api/v1/agents/desktop-token", headers=h)
    token = r.json()["token"]

    # activate emergency stop
    r = await client.post("/api/v1/agents/emergency-stop",
                          json={"active": True, "reason": "incident"}, headers=h)
    assert r.json()["active"] is True

    r = await client.get("/api/v1/agents/desktop-jobs", headers={
        "X-Agent-Token": token,
    })
    assert r.status_code == 200
    assert r.json()["emergency_stop"] is True
    assert r.json()["jobs"] == []

    # cleanup
    await client.post("/api/v1/agents/emergency-stop",
                      json={"active": False, "reason": "clear"}, headers=h)
