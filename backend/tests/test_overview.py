"""Command-center overview endpoint — shape + tenant isolation."""
from __future__ import annotations

import uuid


async def test_overview_shape(client, owner):
    h = owner["headers"]
    # seed some real data first
    await client.post("/api/v1/work/tasks", json={"title": "ov task"}, headers=h)
    await client.post("/api/v1/crm/leads", json={"name": "ov lead"}, headers=h)
    await client.post("/api/v1/crm/deals", json={
        "title": "ov deal", "value": 750, "stage": "proposal",
    }, headers=h)
    await client.post("/api/v1/hr/employees", json={
        "employee_code": "OV-1", "full_name": "Overview Person",
    }, headers=h)
    await client.post("/api/v1/inventory/products", json={
        "sku": "OV-SKU", "name": "ov product", "quantity": 1, "reorder_level": 5,
    }, headers=h)

    r = await client.get("/api/v1/orgs/overview", headers=h)
    assert r.status_code == 200, r.text
    d = r.json()

    assert d["tasks"]["total"] >= 1
    assert "todo" in d["tasks"]["by_status"]
    assert d["crm"]["leads"] >= 1
    assert d["crm"]["open_deals"] >= 1
    assert d["crm"]["pipeline_value"] >= 750
    assert d["hr"]["employees"] >= 1
    assert d["inventory"]["products"] >= 1
    assert d["inventory"]["low_stock"] >= 1
    assert d["approvals"]["pending"] >= 0
    assert d["emergency_stop"] is False
    assert d["plan"] == "free"
    assert isinstance(d["recent_audit"], list)
    assert d["recent_audit"], "audit entries should exist after seeded writes"


async def test_overview_isolated_between_orgs(client):
    suffix = uuid.uuid4().hex[:8]

    async def reg(prefix: str) -> dict:
        r = await client.post("/api/v1/auth/register", json={
            "organization_name": f"{prefix} {suffix}",
            "email": f"{prefix}-{suffix}@example.com",
            "password": "Str0ng!Passw0rd",
            "full_name": f"{prefix} User",
        })
        assert r.status_code == 201, r.text
        return {"Authorization": f"Bearer {r.json()['access_token']}"}

    h1 = await reg("OvA")
    h2 = await reg("OvB")

    await client.post("/api/v1/work/tasks", json={"title": "alpha secret"}, headers=h1)
    await client.post("/api/v1/crm/leads", json={"name": "alpha lead"}, headers=h1)

    r1 = await client.get("/api/v1/orgs/overview", headers=h1)
    r2 = await client.get("/api/v1/orgs/overview", headers=h2)
    assert r1.status_code == 200 and r2.status_code == 200

    d1, d2 = r1.json(), r2.json()
    assert d1["tasks"]["total"] >= 1
    assert d2["tasks"]["total"] == 0
    assert d1["crm"]["leads"] >= 1
    assert d2["crm"]["leads"] == 0
    # B must not see A's audit actions
    for entry in d2["recent_audit"]:
        assert "alpha" not in str(entry).lower()
