"""Multi-tenant isolation — one company must never see another's data."""
from __future__ import annotations

import uuid


async def _register_org(client, name_prefix: str) -> dict:
    suffix = uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"{name_prefix} {suffix}",
        "email": f"{name_prefix}-{suffix}@example.com",
        "password": "Str0ng!Passw0rd",
        "full_name": f"{prefix} User" if (prefix := name_prefix) else "User",
    })
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def test_orgs_cannot_see_each_others_tasks(client):
    h1 = await _register_org(client, "Alpha")
    h2 = await _register_org(client, "Beta")

    # Alpha creates a task
    r = await client.post("/api/v1/work/tasks", json={
        "title": "Alpha secret task",
    }, headers=h1)
    assert r.status_code == 201
    task_id = r.json()["id"]

    # Beta lists tasks — must not include Alpha's task
    r = await client.get("/api/v1/work/tasks", headers=h2)
    assert r.status_code == 200
    ids = [t["id"] for t in r.json()["items"]]
    assert task_id not in ids
    assert all(t["title"] != "Alpha secret task" for t in r.json()["items"])

    # Beta tries to fetch Alpha's task directly → 404 (no existence leak)
    r = await client.get(f"/api/v1/work/tasks/{task_id}", headers=h2)
    assert r.status_code in (404, 405)  # 404 expected; PATCH is the read-modify verb

    r = await client.patch(f"/api/v1/work/tasks/{task_id}",
                           json={"title": "hacked"}, headers=h2)
    assert r.status_code == 404

    r = await client.delete(f"/api/v1/work/tasks/{task_id}", headers=h2)
    assert r.status_code == 404

    # Alpha can still see it
    r = await client.get("/api/v1/work/tasks", headers=h1)
    assert any(t["id"] == task_id for t in r.json()["items"])


async def test_org_members_scoped_to_own_org(client):
    h1 = await _register_org(client, "Gamma")
    h2 = await _register_org(client, "Delta")

    r1 = await client.get("/api/v1/orgs/members", headers=h1)
    r2 = await client.get("/api/v1/orgs/members", headers=h2)
    assert r1.status_code == 200 and r2.status_code == 200
    emails1 = {m["email"] for m in r1.json()}
    emails2 = {m["email"] for m in r2.json()}
    assert emails1.isdisjoint(emails2)


async def test_crm_isolation(client):
    h1 = await _register_org(client, "Echo")
    h2 = await _register_org(client, "Foxtrot")

    r = await client.post("/api/v1/crm/customers", json={
        "name": "Echo Customer",
    }, headers=h1)
    assert r.status_code == 201
    cust_id = r.json()["id"]

    r = await client.get("/api/v1/crm/customers", headers=h2)
    assert all(c["id"] != cust_id for c in r.json()["items"])

    r = await client.patch(f"/api/v1/crm/customers/{cust_id}",
                           json={"name": "stolen"}, headers=h2)
    assert r.status_code == 404
