"""RBAC — role permissions enforced end to end."""
from __future__ import annotations

import uuid


async def _org_with_member(client, member_role: str) -> tuple[dict, dict]:
    """Register owner org, invite a member with `member_role`, accept invite."""
    suffix = uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"RBAC {suffix}",
        "email": f"owner-{suffix}@example.com",
        "password": "Str0ng!Passw0rd",
        "full_name": "Owner",
    })
    assert r.status_code == 201, r.text
    owner_headers = {"Authorization": f"Bearer {r.json()['access_token']}"}

    member_email = f"member-{suffix}@example.com"
    r = await client.post("/api/v1/orgs/members/invite", json={
        "email": member_email, "role": member_role,
    }, headers=owner_headers)
    assert r.status_code == 201, r.text
    invite_token = r.json()["invite_token"]

    r = await client.post("/api/v1/auth/accept-invite", json={
        "invite_token": invite_token,
        "password": "Str0ng!Passw0rd",
        "full_name": "Member",
    })
    assert r.status_code == 200, r.text
    member_headers = {"Authorization": f"Bearer {r.json()['access_token']}"}
    return owner_headers, member_headers


async def test_viewer_cannot_create_tasks(client):
    _, viewer_h = await _org_with_member(client, "viewer")
    r = await client.post("/api/v1/work/tasks", json={"title": "nope"},
                          headers=viewer_h)
    assert r.status_code == 403


async def test_employee_can_create_but_not_manage_members(client):
    _, emp_h = await _org_with_member(client, "employee")
    r = await client.post("/api/v1/work/tasks", json={"title": "my task"},
                          headers=emp_h)
    assert r.status_code == 201

    r = await client.post("/api/v1/orgs/members/invite", json={
        "email": "x@example.com", "role": "admin",
    }, headers=emp_h)
    assert r.status_code == 403


async def test_employee_cannot_touch_billing(client):
    _, emp_h = await _org_with_member(client, "employee")
    r = await client.post("/api/v1/billing/checkout", json={
        "plan_code": "pro", "provider": "stripe",
    }, headers=emp_h)
    assert r.status_code == 403


async def test_manager_can_create_leads_and_approve(client):
    _, mgr_h = await _org_with_member(client, "manager")
    r = await client.post("/api/v1/crm/leads", json={"name": "Mgr Lead"},
                          headers=mgr_h)
    assert r.status_code == 201

    r = await client.get("/api/v1/agents/approvals", headers=mgr_h)
    assert r.status_code == 200


async def test_employee_cannot_enable_emergency_stop(client):
    _, emp_h = await _org_with_member(client, "employee")
    r = await client.post("/api/v1/agents/emergency-stop",
                          json={"active": True, "reason": "test"},
                          headers=emp_h)
    assert r.status_code == 403


async def test_invitation_cannot_exceed_inviter_rank(client):
    suffix = uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"Rank {suffix}",
        "email": f"mgr-{suffix}@example.com",
        "password": "Str0ng!Passw0rd",
        "full_name": "Manager",
    })
    owner_h = {"Authorization": f"Bearer {r.json()['access_token']}"}

    # owner invites a manager
    r = await client.post("/api/v1/orgs/members/invite", json={
        "email": f"m-{suffix}@example.com", "role": "manager",
    }, headers=owner_h)
    inv1 = r.json()["invite_token"]
    r = await client.post("/api/v1/auth/accept-invite", json={
        "invite_token": inv1, "password": "Str0ng!Passw0rd", "full_name": "Mgr",
    })
    mgr_h = {"Authorization": f"Bearer {r.json()['access_token']}"}

    # manager tries to invite an admin → forbidden
    r = await client.post("/api/v1/orgs/members/invite", json={
        "email": f"evil-{suffix}@example.com", "role": "admin",
    }, headers=mgr_h)
    assert r.status_code == 403
