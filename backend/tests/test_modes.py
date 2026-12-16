"""Operating modes (spec Part 28): research / assisted / authorized.

IMPORTANT: the test DB is shared for the whole session, so every test
that flips the mode restores `assisted` in a `finally` block — a crash
must never leak mode state into another test.

Covered:
- GET default = assisted + honest per-mode info
- change needs org.edit permission AND the account password
- research: external tools blocked (blocked_mode step, no approval row,
  run status "blocked"), internal safe tools still work
- authorized: approval auto-approved + executed through the SAME
  executor the Approvals page uses, honest outbox marker when SMTP is
  missing, and an approval.auto_approved audit row
"""
from __future__ import annotations

import json as _json
import uuid


async def _set_mode(client, headers, mode, password="Str0ng!Passw0rd"):
    return await client.post(
        "/api/v1/orgs/mode",
        json={"mode": mode, "password": password},
        headers=headers,
    )


def _items(payload):
    """GET /agents/approvals returns a bare list."""
    if isinstance(payload, dict):
        return payload.get("items", [])
    return payload


async def _restore_mode(client, headers):
    await _set_mode(client, headers, "assisted")


async def test_default_mode_is_assisted_with_honest_info(client, owner):
    r = await client.get("/api/v1/orgs/mode", headers=owner["headers"])
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["mode"] == "assisted"
    assert data["default"] == "assisted"
    assert set(data["modes"]) == {"research", "assisted", "authorized"}
    assert data["info"]["research"]["label"] == "Research"
    assert "BLOCKED" in data["info"]["research"]["detail"]
    assert "audit" in data["info"]["authorized"]["detail"].lower()


async def test_mode_change_needs_password_and_permission(client, owner):
    h = owner["headers"]

    # wrong password → honest 422, mode untouched
    r = await _set_mode(client, h, "research", password="wrong-pass")
    assert r.status_code == 422, r.text
    assert "Password incorrect" in r.json()["detail"]

    # unknown mode → 422
    r = await _set_mode(client, h, "not-a-real-mode")
    assert r.status_code == 422, r.text

    # viewer (no org.edit) → 403
    suffix = uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"Modes {suffix}",
        "email": f"mowner-{suffix}@example.com",
        "password": "Str0ng!Passw0rd", "full_name": "Owner",
    })
    owner_h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.post("/api/v1/orgs/members/invite", json={
        "email": f"mviewer-{suffix}@example.com", "role": "viewer",
    }, headers=owner_h)
    r = await client.post("/api/v1/auth/accept-invite", json={
        "invite_token": r.json()["invite_token"],
        "password": "Str0ng!Passw0rd", "full_name": "Viewer",
    })
    viewer_h = {"Authorization": f"Bearer {r.json()['access_token']}"}

    r = await _set_mode(client, viewer_h, "research")
    assert r.status_code == 403, r.text

    r = await client.get("/api/v1/orgs/mode", headers=owner_h)
    assert r.json()["mode"] == "assisted", "mode must be unchanged"


async def test_research_mode_blocks_side_effects_allows_reads(client, owner):
    h = owner["headers"]
    try:
        r = await _set_mode(client, h, "research")
        assert r.status_code == 200 and r.json()["changed"] is True, r.text

        # external-risk tool (send_email) → blocked before the handler
        r = await client.post("/api/v1/agents/run", json={
            "goal": "send email to boss@example.com about the report",
        }, headers=h)
        assert r.status_code == 201, r.text
        data = r.json()
        blocked = [s for s in data["steps"]
                   if s.get("status") == "blocked_mode"]
        assert blocked, data["steps"]
        assert not [s for s in data["steps"]
                    if s.get("status") == "approval_required"]
        assert data["status"] == "blocked", data["status"]

        # no approval row was created for the blocked action
        r = await client.get("/api/v1/agents/approvals?status=all",
                             headers=h)
        assert not [a for a in _items(r.json())
                    if a["action"] == "send_email"], r.text

        # internal safe tool still works — research can read/draft
        r = await client.post("/api/v1/agents/run", json={
            "goal": "Create a task to call the supplier tomorrow",
        }, headers=h)
        assert r.status_code == 201, r.text
        tools = [s.get("tool") for s in r.json()["steps"]]
        assert "create_task" in tools, r.json()["steps"]
    finally:
        await _restore_mode(client, h)

    r = await client.get("/api/v1/orgs/mode", headers=h)
    assert r.json()["mode"] == "assisted"


async def test_authorized_mode_auto_approves_and_executes(client, owner):
    h = owner["headers"]
    try:
        r = await _set_mode(client, h, "authorized")
        assert r.status_code == 200 and r.json()["changed"] is True, r.text

        r = await client.post("/api/v1/agents/run", json={
            "goal": "send email to boss@example.com about the report",
        }, headers=h)
        assert r.status_code == 201, r.text
        data = r.json()
        ok_steps = [s for s in data["steps"]
                    if s.get("tool") == "send_email"
                    and s.get("status") == "ok"]
        assert ok_steps, data["steps"]
        assert data["status"] == "completed", data["status"]

        # approval exists, approved by the mode, with the REAL outcome
        r = await client.get("/api/v1/agents/approvals?status=all",
                             headers=h)
        a = next((x for x in _items(r.json())
                  if x["action"] == "send_email"), None)
        assert a, "approval row must exist for the audit trail"
        assert a["status"] == "approved"
        assert "Authorized mode" in (a.get("reason") or "")
        payload = a.get("payload") or {}
        if isinstance(payload, str):
            payload = _json.loads(payload)
        # SMTP is not configured in tests → honest outbox marker, no send
        assert payload.get("delivery_status") == "not_sent_no_smtp"
        assert payload.get("outbox_stored_at")

        # every auto-execution is audited
        r = await client.get(
            "/api/v1/security/audit-logs?action=approval.auto_approved",
            headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["items"], "auto-approval must be audited"
    finally:
        await _restore_mode(client, h)


async def test_mode_change_is_audited(client, owner):
    h = owner["headers"]
    try:
        r = await _set_mode(client, h, "research")
        assert r.json()["changed"] is True, r.text
        r = await client.get(
            "/api/v1/security/audit-logs?action=org.mode_changed",
            headers=h)
        rows = r.json()["items"]
        assert rows, "mode change must be audited"
        detail = rows[0]["detail"]
        if isinstance(detail, str):
            detail = _json.loads(detail)
        assert detail["to"] == "research"
        # idempotent second set → changed=False, no duplicate row required
        r = await _set_mode(client, h, "research")
        assert r.json()["changed"] is False, r.text
    finally:
        await _restore_mode(client, h)


async def test_authorized_voice_reply_never_claims_a_send(client, owner):
    """Voice + Authorized mode + SMTP off: the spoken reply must say the
    email was NOT sent (outbox only) and must not append the stale
    'waiting in the Approvals Center' note — the approval was already
    auto-decided, so `approvals` in the response must be empty."""
    from datetime import timedelta

    from app.core.security import create_token

    h = owner["headers"]
    org = await client.get("/api/v1/orgs/current", headers=h)
    token = create_token("desktop-agent", "desktop",
                         timedelta(days=30), org_id=org.json()["id"])
    try:
        r = await _set_mode(client, h, "authorized")
        assert r.json()["changed"] is True, r.text

        r = await client.post(
            "/api/v1/agents/voice-command",
            json={"text": "send email to boss@example.com about the report"},
            headers={"X-Agent-Token": token})
        assert r.status_code == 200, r.text
        data = r.json()

        # auto-decided approvals are NOT "waiting" — must be filtered out
        assert data["approvals"] == [], data["approvals"]

        reply = (data["reply"] or "").lower()
        assert reply, data
        assert "approvals center" not in reply, (
            "stale 'waiting for approval' note on an executed action")
        assert "successfully sent" not in reply, (
            "reply must not claim a send that did not happen")
        # SMTP is off in tests → the instant template must say outbox/not sent
        assert "not sent" in reply and "outbox" in reply, reply
    finally:
        await _restore_mode(client, h)
