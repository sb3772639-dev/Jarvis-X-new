"""Business modules — tasks, CRM, finance totals, HR, inventory."""
from __future__ import annotations


async def test_task_lifecycle(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/work/tasks", json={
        "title": "Prepare Q1 report", "priority": "high", "tags": ["finance"],
    }, headers=h)
    assert r.status_code == 201
    tid = r.json()["id"]

    r = await client.patch(f"/api/v1/work/tasks/{tid}",
                           json={"status": "in_progress"}, headers=h)
    assert r.status_code == 200
    assert r.json()["task"]["status"] == "in_progress"

    r = await client.patch(f"/api/v1/work/tasks/{tid}",
                           json={"status": "done"}, headers=h)
    assert r.status_code == 200
    assert r.json()["task"]["completed_at"] is not None

    r = await client.get("/api/v1/work/tasks?status=done", headers=h)
    assert any(t["id"] == tid for t in r.json()["items"])


async def test_lead_to_customer_conversion(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/crm/leads", json={
        "name": "Jane Doe", "company": "Acme", "email": "jane@acme.com",
        "source": "referral",
    }, headers=h)
    assert r.status_code == 201
    lead_id = r.json()["id"]

    r = await client.post(f"/api/v1/crm/leads/{lead_id}/convert", headers=h)
    assert r.status_code == 201
    cust_id = r.json()["customer_id"]

    r = await client.get("/api/v1/crm/customers", headers=h)
    assert any(c["id"] == cust_id for c in r.json()["items"])


async def test_deal_pipeline_math(client, owner):
    h = owner["headers"]
    for value, stage in [(1000, "lead"), (2000, "proposal"), (500, "won")]:
        r = await client.post("/api/v1/crm/deals", json={
            "title": f"Deal {value}", "value": value, "stage": stage,
        }, headers=h)
        assert r.status_code == 201
    r = await client.get("/api/v1/crm/deals", headers=h)
    pipe = r.json()["pipeline"]
    assert pipe["lead"]["count"] == 1
    assert pipe["proposal"]["value"] == 2000
    assert pipe["won"]["value"] == 500


async def test_invoice_totals(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/finance/invoices", json={
        "customer_name": "VAT Corp",
        "issue_date": "2026-12-01",
        "due_date": "2026-12-31",
        "items": [
            {"description": "Consulting", "qty": 2, "unit_price": 500},
            {"description": "License", "qty": 1, "unit_price": 100},
        ],
        "tax_rate": 10,
        "currency": "usd",
    }, headers=h)
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["number"].startswith("INV-")
    assert data["total"] == 1210.0  # (1000+100) * 1.10

    r = await client.get("/api/v1/finance/summary", headers=h)
    s = r.json()
    assert s["collected_total"] == 0
    assert s["outstanding_total"] == 0  # still draft
    assert s["invoices_by_status"]["draft"]["total"] == 1210.0


async def test_hr_employee_and_leave(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/hr/employees", json={
        "employee_code": "EMP-001", "full_name": "Ali Khan",
        "designation": "Engineer",
    }, headers=h)
    assert r.status_code == 201
    emp_id = r.json()["id"]

    r = await client.post("/api/v1/hr/leave", json={
        "employee_id": emp_id, "leave_type": "annual",
        "start_date": "2026-12-14", "end_date": "2026-12-16",
        "reason": "Family trip",
    }, headers=h)
    assert r.status_code == 201
    leave_id = r.json()["id"]

    r = await client.post(f"/api/v1/hr/leave/{leave_id}/decide",
                          json={"decision": "approved"}, headers=h)
    assert r.status_code == 200
    assert r.json()["status"] == "approved"

    # duplicate employee code rejected
    r = await client.post("/api/v1/hr/employees", json={
        "employee_code": "EMP-001", "full_name": "Impostor",
    }, headers=h)
    assert r.status_code == 409


async def test_inventory_stock_movement(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/inventory/products", json={
        "sku": "SKU-1", "name": "Widget", "quantity": 10, "reorder_level": 3,
    }, headers=h)
    assert r.status_code == 201
    pid = r.json()["id"]

    r = await client.post("/api/v1/inventory/movements", json={
        "product_id": pid, "delta": -4, "reason": "sale",
    }, headers=h)
    assert r.status_code == 201
    assert r.json()["quantity"] == 6

    # cannot go negative
    r = await client.post("/api/v1/inventory/movements", json={
        "product_id": pid, "delta": -100, "reason": "sale",
    }, headers=h)
    assert r.status_code == 422

    r = await client.get("/api/v1/inventory/products", headers=h)
    item = next(p for p in r.json()["items"] if p["id"] == pid)
    assert item["quantity"] == 6
