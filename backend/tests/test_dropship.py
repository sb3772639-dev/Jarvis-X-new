"""Dropshipping + Shopify tests — honest data, margin math, order guards."""
from __future__ import annotations

from app.modules.dropship import margin_snapshot


# ------------------------------------------------------------ pure logic

def test_margin_snapshot_math():
    m = margin_snapshot(unit_cost=10, shipping=5, price=40,
                        platform_fee_pct=10, ads_cost=5)
    # fee = 4; profit = 40 - 10 - 5 - 4 - 5 = 16; margin = 40%
    assert m["platform_fee_usd"] == 4.0
    assert m["profit_usd"] == 16.0
    assert m["margin_pct"] == 40.0
    assert m["meets_50_target"] is False


def test_margin_snapshot_50_target_and_zero_price():
    m = margin_snapshot(10, 5, 40)  # profit 25 -> 62.5%
    assert m["meets_50_target"] is True
    z = margin_snapshot(10, 5, 0)
    assert z["margin_pct"] == 0.0
    assert "not a promise" in z["note"]


# --------------------------------------------------------------- research

async def test_research_ok_path_labeled_demo(client, owner, monkeypatch):
    import app.api.v1.dropship as mod

    async def fake_research(query, limit=8):
        return {"status": "ok", "provider": "dummyjson_demo",
                "results": [{"title": "LED strip", "price": 12.99,
                             "source": "demo"}],
                "note": "DEMO catalog data"}

    monkeypatch.setattr(mod, "research_products", fake_research)
    r = await client.post("/api/v1/dropship/research",
                          headers=owner["headers"],
                          json={"query": "led lights"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["provider"] == "dummyjson_demo"
    assert data["results"][0]["source"] == "demo"
    assert "DEMO" in data["note"]

    # history remembers the run honestly
    hist = (await client.get("/api/v1/dropship/research",
                             headers=owner["headers"])).json()
    assert any(h["query"] == "led lights" and
               h["provider"] == "dummyjson_demo" for h in hist)


async def test_research_unavailable_honest_fallback(client, owner,
                                                    monkeypatch):
    import app.api.v1.dropship as mod

    async def fake_research(query, limit=8):
        return {"status": "unavailable", "provider": "none",
                "results": [], "note": "provider unreachable",
                "ideas": [{"title": "x", "category": "home"}]}

    monkeypatch.setattr(mod, "research_products", fake_research)
    r = await client.post("/api/v1/dropship/research",
                          headers=owner["headers"],
                          json={"query": "anything"})
    data = r.json()
    assert data["status"] == "unavailable"
    assert data["ideas"]  # static ideas offered, not fake results


# -------------------------------------------------------------- status

async def test_status_reports_shopify_not_configured(client, owner):
    r = await client.get("/api/v1/dropship/status", headers=owner["headers"])
    assert r.status_code == 200
    data = r.json()
    assert data["shopify"]["configured"] is False
    assert data["shopify"]["status"] == "not_configured"
    assert "SHOPIFY_STORE_DOMAIN" in data["shopify"]["hint"]
    assert "dummyjson_demo" in data["research_provider"]


# ------------------------------------------------------------- products

async def test_product_create_computes_margin(client, owner):
    r = await client.post("/api/v1/dropship/products",
                          headers=owner["headers"],
                          json={"title": "LED strip 5m",
                                "unit_cost_usd": 8, "shipping_usd": 3,
                                "selling_price_usd": 29.99,
                                "platform_fee_pct": 5})
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["margin_source"] == "computed"
    # profit = 29.99 - 8 - 3 - 1.50 = 17.49
    assert p["profit_usd"] == 17.49
    assert p["margin_pct"] > 50
    assert p["status"] == "selected"

    rows = (await client.get("/api/v1/dropship/products",
                             headers=owner["headers"])).json()
    assert any(x["id"] == p["id"] for x in rows)

    d = await client.delete(f"/api/v1/dropship/products/{p['id']}",
                            headers=owner["headers"])
    assert d.status_code == 200


# ------------------------------------------------------------- suppliers

async def test_supplier_default_not_verified(client, owner):
    r = await client.post("/api/v1/dropship/suppliers",
                          headers=owner["headers"],
                          json={"name": "Acme Traders",
                                "country": "PK"})
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["verification"] == "not_verified"

    # manual verify by human
    v = await client.put(f"/api/v1/dropship/suppliers/{s['id']}/verify",
                         headers=owner["headers"],
                         json={"verification": "verified_manually",
                               "verification_note": "called + sample order"})
    assert v.status_code == 200
    assert v.json()["verification"] == "verified_manually"


# ---------------------------------------------------------------- orders

async def _mk_order(client, owner, **over):
    payload = {"order_number": "DO-1001", "product_title": "LED strip",
               "qty": 2, "unit_cost_usd": 8, "selling_price_usd": 29.99}
    payload.update(over)
    r = await client.post("/api/v1/dropship/orders",
                          headers=owner["headers"], json=payload)
    assert r.status_code == 201, r.text
    return r.json()


async def test_order_fulfilled_requires_confirmation(client, owner):
    o = await _mk_order(client, owner)
    r = await client.patch(f"/api/v1/dropship/orders/{o['id']}",
                           headers=owner["headers"],
                           json={"status": "fulfilled"})
    assert r.status_code == 422
    assert "fulfillment_confirmed" in r.json()["detail"]

    r2 = await client.patch(f"/api/v1/dropship/orders/{o['id']}",
                            headers=owner["headers"],
                            json={"status": "fulfilled",
                                  "fulfillment_confirmed": True,
                                  "tracking_number": "TRACK123"})
    assert r2.status_code == 200
    assert r2.json()["status"] == "fulfilled"
    assert r2.json()["fulfillment_confirmed"] is True


async def test_refund_must_pass_through_request_state(client, owner):
    o = await _mk_order(client, owner, order_number="DO-1002")
    r = await client.patch(f"/api/v1/dropship/orders/{o['id']}",
                           headers=owner["headers"],
                           json={"status": "refunded"})
    assert r.status_code == 422
    assert "refund_requested" in r.json()["detail"]

    r2 = await client.patch(f"/api/v1/dropship/orders/{o['id']}",
                            headers=owner["headers"],
                            json={"status": "refund_requested"})
    assert r2.status_code == 200

    r3 = await client.patch(f"/api/v1/dropship/orders/{o['id']}",
                            headers=owner["headers"],
                            json={"status": "refunded"})
    assert r3.status_code == 200
    assert r3.json()["status"] == "refunded"


# --------------------------------------------------------------- shopify

async def test_shopify_endpoints_honest_not_configured(client, owner):
    for path in ("/dropship/shopify/products",
                 "/dropship/shopify/orders",
                 "/dropship/shopify/inventory",
                 "/dropship/shopify/sales-report"):
        r = await client.get(f"/api/v1{path}", headers=owner["headers"])
        assert r.status_code == 200, path
        data = r.json()
        assert data["status"] == "not_configured", path
        assert data["configured"] is False
        assert "SHOPIFY_ADMIN_TOKEN" in data["hint"]


async def test_shopify_update_without_keys_not_configured(client, owner):
    r = await client.patch("/api/v1/dropship/shopify/products/12345",
                           headers=owner["headers"],
                           json={"price": 19.99})
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "not_configured"
    # audit trail still records the attempt
    logs = (await client.get("/api/v1/security/audit-logs?limit=50",
                             headers=owner["headers"])).json()
    items = logs.get("items", logs if isinstance(logs, list) else [])
    assert any("shopify" in str(i.get("action", "")) for i in items)


async def test_shopify_update_empty_payload_422(client, owner):
    r = await client.patch("/api/v1/dropship/shopify/products/12345",
                           headers=owner["headers"], json={})
    assert r.status_code == 422


# ---------------------------------------------------- csv import (pure)

def test_parse_products_csv_missing_required_column():
    from app.modules.dropship.csv_import import parse_products_csv

    out = parse_products_csv("foo,bar\n1,2")
    assert out["rows"] == []
    assert out["total"] == 0
    assert "missing required column" in out["errors"][0]
    assert "title" in out["errors"][0]


def test_parse_products_csv_rejects_bad_numbers():
    from app.modules.dropship.csv_import import parse_products_csv

    out = parse_products_csv("title,unit_cost_usd\nWidget,abc")
    assert out["rows"] == []          # never silently zero-filled
    assert "line 2" in out["errors"][0]
    assert "not a number" in out["errors"][0]


def test_parse_products_csv_negative_cost_rejected():
    from app.modules.dropship.csv_import import parse_products_csv

    out = parse_products_csv("title,unit_cost_usd\nWidget,-5")
    assert out["rows"] == []
    assert "negative" in out["errors"][0]


def test_parse_products_csv_duplicate_rows_in_file():
    from app.modules.dropship.csv_import import parse_products_csv

    out = parse_products_csv("title\nWidget\nwidget\nOther")
    assert len(out["rows"]) == 2      # case-insensitive dup skipped
    assert any("duplicate" in e for e in out["errors"])


def test_parse_products_csv_empty_and_no_header():
    from app.modules.dropship.csv_import import parse_products_csv

    assert parse_products_csv("")["total"] == 0
    assert parse_products_csv("   ")["total"] == 0


# ------------------------------------------------- product edit (PATCH)

async def test_product_patch_recomputes_margin_from_full_costs(client,
                                                               owner):
    h = owner["headers"]
    r = await client.post("/api/v1/dropship/products", headers=h,
                          json={"title": "Patch target",
                                "unit_cost_usd": 10, "shipping_usd": 5,
                                "selling_price_usd": 40})
    p = r.json()
    assert p["profit_usd"] == 25.0    # 40 - 10 - 5

    # change ONLY the price — untouched inputs must survive
    r2 = await client.patch(f"/api/v1/dropship/products/{p['id']}",
                            headers=h, json={"selling_price_usd": 50,
                                             "status": "listed"})
    assert r2.status_code == 200, r2.text
    q = r2.json()
    assert q["unit_cost_usd"] == 10
    assert q["shipping_usd"] == 5
    assert q["profit_usd"] == 35.0    # 50 - 10 - 5
    assert q["margin_pct"] == 70.0
    assert q["margin_source"] == "computed"
    assert q["status"] == "listed"

    # audit records the edit
    logs = (await client.get("/api/v1/security/audit-logs?limit=50",
                             headers=h)).json()
    items = logs.get("items", logs if isinstance(logs, list) else [])
    assert any(i.get("action") == "dropship.product.update"
               for i in items)


async def test_product_patch_validation(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/dropship/products", headers=h,
                          json={"title": "Guarded"})
    pid = r.json()["id"]

    # invalid status -> 422 (pydantic pattern)
    r1 = await client.patch(f"/api/v1/dropship/products/{pid}",
                            headers=h, json={"status": "sold_out"})
    assert r1.status_code == 422

    # empty patch -> explicit 422, not a silent no-op
    r2 = await client.patch(f"/api/v1/dropship/products/{pid}",
                            headers=h, json={})
    assert r2.status_code == 422
    assert "Nothing to update" in r2.json()["detail"]

    # explicit null on a required column -> 422 (not a 500)
    r3 = await client.patch(f"/api/v1/dropship/products/{pid}",
                            headers=h, json={"title": None})
    assert r3.status_code == 422

    # unknown id -> 404
    r4 = await client.patch("/api/v1/dropship/products/nope",
                            headers=h, json={"title": "x"})
    assert r4.status_code == 404


# ------------------------------------------------------- csv endpoints

CSV_OK = ("title,unit_cost_usd,shipping_usd,selling_price_usd,"
          "platform_fee_pct,category\n"
          "USB-C hub,12,3,39.99,5,electronics\n"
          "Desk lamp,8,2,29.99,0,home\n")


async def test_products_csv_import_creates_with_margins(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/dropship/products/import", headers=h,
                          json={"csv": CSV_OK})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["created"] == 2
    assert data["duplicates"] == 0
    assert data["errors"] == []

    rows = (await client.get("/api/v1/dropship/products",
                             headers=h)).json()
    hub = next(x for x in rows if x["title"] == "USB-C hub")
    # 39.99 - 12 - 3 - (5% of 39.99 = 2.00) = 22.99
    assert hub["profit_usd"] == 22.99
    assert hub["margin_source"] == "computed"
    assert hub["source"] == "csv_import"
    assert hub["status"] == "selected"


async def test_products_csv_import_reports_bad_rows(client, owner):
    h = owner["headers"]
    bad = ("title,unit_cost_usd\n"
           "Good row,10\n"          # line 2 — valid
           ",99\n"                  # line 3 — missing title
           "Bad number,abc\n")      # line 4 — non-numeric cost
    r = await client.post("/api/v1/dropship/products/import", headers=h,
                          json={"csv": bad})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["created"] == 1
    assert any(e.startswith("line 3") for e in data["errors"])
    assert any(e.startswith("line 4") for e in data["errors"])
    # the bad rows never became products
    rows = (await client.get("/api/v1/dropship/products",
                             headers=h)).json()
    titles = [x["title"] for x in rows]
    assert "Good row" in titles
    assert "Bad number" not in titles


async def test_products_csv_import_dry_run_writes_nothing(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/dropship/products/import", headers=h,
                          json={"csv": CSV_OK, "dry_run": True})
    assert r.status_code == 200
    data = r.json()
    assert data["dry_run"] is True
    assert data["valid_rows"] == 2
    assert data["created"] == 0
    rows = (await client.get("/api/v1/dropship/products",
                             headers=h)).json()
    assert rows == []


async def test_products_csv_import_missing_column_422(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/dropship/products/import", headers=h,
                          json={"csv": "foo,bar\n1,2"})
    assert r.status_code == 422
    assert "title" in r.json()["detail"]


async def test_products_csv_import_duplicates_counted(client, owner):
    h = owner["headers"]
    r1 = await client.post("/api/v1/dropship/products/import", headers=h,
                           json={"csv": CSV_OK})
    assert r1.json()["created"] == 2
    r2 = await client.post("/api/v1/dropship/products/import", headers=h,
                           json={"csv": CSV_OK})
    d2 = r2.json()
    assert d2["created"] == 0
    assert d2["duplicates"] == 2     # existing titles skipped, not dupd


async def test_suppliers_csv_import_stays_not_verified(client, owner):
    h = owner["headers"]
    csv_text = ("name,country,lead_time_days\n"
                "Alpha Traders,PK,7\n"
                "Beta Wholesale,CN,14\n")
    r = await client.post("/api/v1/dropship/suppliers/import", headers=h,
                          json={"csv": csv_text})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2

    rows = (await client.get("/api/v1/dropship/suppliers",
                             headers=h)).json()
    alpha = next(x for x in rows if x["name"] == "Alpha Traders")
    # an import can never claim verification
    assert alpha["verification"] == "not_verified"
    assert alpha["lead_time_days"] == 7


# ---------------------------------------------------- inventory link

async def test_link_inventory_roundtrip(client, owner):
    h = owner["headers"]
    inv = await client.post("/api/v1/inventory/products", headers=h,
                            json={"sku": "DS-LINK-1", "name": "Linked widget",
                                  "quantity": 10})
    assert inv.status_code == 201, inv.text
    inv_id = inv.json()["id"]

    p = (await client.post("/api/v1/dropship/products", headers=h,
                           json={"title": "Linked dropship"})).json()

    r = await client.post(
        f"/api/v1/dropship/products/{p['id']}/link-inventory",
        headers=h, json={"inventory_product_id": inv_id})
    assert r.status_code == 200, r.text
    assert r.json()["inventory_product_id"] == inv_id

    # visible in the list too
    rows = (await client.get("/api/v1/dropship/products",
                             headers=h)).json()
    listed = next(x for x in rows if x["id"] == p["id"])
    assert listed["inventory_product_id"] == inv_id

    # unlink clears it
    u = await client.delete(
        f"/api/v1/dropship/products/{p['id']}/link-inventory",
        headers=h)
    assert u.status_code == 200
    assert u.json()["inventory_product_id"] is None


async def test_link_inventory_rejects_unknown_target(client, owner):
    h = owner["headers"]
    p = (await client.post("/api/v1/dropship/products", headers=h,
                           json={"title": "Orphan"})).json()
    r = await client.post(
        f"/api/v1/dropship/products/{p['id']}/link-inventory",
        headers=h, json={"inventory_product_id": "does-not-exist"})
    assert r.status_code == 404
    r2 = await client.post(
        "/api/v1/dropship/products/nope/link-inventory",
        headers=h, json={"inventory_product_id": "x"})
    assert r2.status_code == 404


# -------------------------------------------- research auto-refresh

async def test_research_auto_refresh_toggle(client, owner, monkeypatch):
    import app.api.v1.dropship as mod

    async def fake_research(query, limit=8):
        return {"status": "ok", "provider": "dummyjson_demo",
                "results": [{"title": "x", "source": "demo"}],
                "note": "DEMO"}

    monkeypatch.setattr(mod, "research_products", fake_research)
    h = owner["headers"]
    r = await client.post("/api/v1/dropship/research", headers=h,
                          json={"query": "auto refresh me"})
    assert r.status_code == 200
    hist = (await client.get("/api/v1/dropship/research",
                             headers=h)).json()
    rid = next(x["id"] for x in hist if x["query"] == "auto refresh me")
    assert hist[0]["auto_refresh"] is False   # opt-in, default off

    t = await client.patch(f"/api/v1/dropship/research/{rid}",
                           headers=h, json={"auto_refresh": True})
    assert t.status_code == 200
    assert t.json()["auto_refresh"] is True

    hist2 = (await client.get("/api/v1/dropship/research",
                              headers=h)).json()
    assert next(x for x in hist2 if x["id"] == rid)["auto_refresh"] is True


# ------------------------------------------------------ automation jobs

async def _flagged_research(client, owner, query: str) -> str:
    """Create a research row via the API and turn auto_refresh on."""
    h = owner["headers"]
    import app.api.v1.dropship as mod

    async def fake_research(q, limit=8):
        return {"status": "ok", "provider": "dummyjson_demo",
                "results": [{"title": "r", "source": "demo"}],
                "note": "DEMO"}

    orig = mod.research_products
    mod.research_products = fake_research
    try:
        await client.post("/api/v1/dropship/research", headers=h,
                          json={"query": query})
    finally:
        mod.research_products = orig
    hist = (await client.get("/api/v1/dropship/research",
                             headers=h)).json()
    rid = next(x["id"] for x in hist if x["query"] == query)
    await client.patch(f"/api/v1/dropship/research/{rid}", headers=h,
                       json={"auto_refresh": True})
    return rid


async def _age_research(rid: str, hours: float) -> None:
    """Backdate a research row so the 24h window has elapsed."""
    from datetime import datetime, timedelta, timezone

    from app.core.database import SessionLocal
    from app.models.dropship import DropResearchQuery

    async with SessionLocal() as db:
        row = await db.get(DropResearchQuery, rid)
        row.created_at = (datetime.now(timezone.utc)
                          - timedelta(hours=hours))
        await db.commit()


async def test_auto_refresh_runs_once_after_24h(client, owner, monkeypatch):
    from app.core.database import SessionLocal
    from app.modules.dropship import automation

    calls = []

    async def fake_research(query, limit=8):
        calls.append(query)
        return {"status": "ok", "provider": "dummyjson_demo",
                "results": [{"title": "fresh", "source": "demo"}],
                "note": "DEMO catalog data"}

    monkeypatch.setattr("app.modules.dropship.research_products",
                        fake_research)

    rid = await _flagged_research(client, owner, "led strip search")
    await _age_research(rid, hours=25)

    async with SessionLocal() as db:
        n1 = await automation.refresh_due_research(db)
        n2 = await automation.refresh_due_research(db)  # fresh now
    assert n1 == 1
    assert n2 == 0               # 24h gate — not every tick
    assert calls == ["led strip search"]

    # the refresh row exists, labeled demo, flagged for next cycle
    hist = (await client.get("/api/v1/dropship/research",
                             headers=owner["headers"])).json()
    runs = [x for x in hist if x["query"] == "led strip search"]
    assert len(runs) == 2
    assert all(x["provider"] == "dummyjson_demo" for x in runs)


async def test_auto_refresh_respects_emergency_stop(client, owner,
                                                    monkeypatch):
    from datetime import datetime, timezone

    from app.core.database import SessionLocal
    from app.models.dropship import DropResearchQuery
    from app.models.work import EmergencyStop
    from app.modules.dropship import automation

    calls = []

    async def fake_research(query, limit=8):
        calls.append(query)
        return {"status": "ok", "provider": "dummyjson_demo",
                "results": [], "note": "DEMO"}

    monkeypatch.setattr("app.modules.dropship.research_products",
                        fake_research)

    rid = await _flagged_research(client, owner, "stopped search")
    await _age_research(rid, hours=30)

    async with SessionLocal() as db:
        row = await db.get(DropResearchQuery, rid)
        org_id = row.organization_id
        db.add(EmergencyStop(organization_id=org_id, active=True,
                             reason="test",
                             activated_at=datetime.now(timezone.utc)))
        await db.commit()
        n = await automation.refresh_due_research(db)

    assert n == 0
    assert calls == []           # stopped org's refresh never ran

    # release the stop -> refresh happens on the next tick
    async with SessionLocal() as db:
        stop = await db.get(EmergencyStop, org_id)
        stop.active = False
        await db.commit()
        n2 = await automation.refresh_due_research(db)
    assert n2 == 1
    assert calls == ["stopped search"]


async def test_shopify_sync_honest_not_configured():
    from app.core.database import SessionLocal
    from app.modules.dropship import automation

    async with SessionLocal() as db:
        out = await automation.shopify_sync(db)
    assert out["status"] == "not_configured"
    assert out["pushed"] == 0 and out["pulled"] == 0
    assert "SHOPIFY" in (out.get("hint") or "SHOPIFY_ADMIN_TOKEN")


async def test_pending_order_digest_deduped_per_day(client, owner):
    from app.core.database import SessionLocal
    from app.models.notifications import Notification
    from app.modules.dropship import automation
    from sqlalchemy import select

    h = owner["headers"]
    r = await client.post("/api/v1/dropship/orders", headers=h,
                          json={"order_number": "DO-DIGEST",
                                "product_title": "Digest item"})
    assert r.status_code == 201
    org = None
    async with SessionLocal() as db:
        from app.models.dropship import DropOrder

        order = await db.scalar(select(DropOrder).where(
            DropOrder.order_number == "DO-DIGEST"))
        org = order.organization_id
        n1 = await automation.pending_order_digest(db)
        n2 = await automation.pending_order_digest(db)  # same day

    assert n1 >= 1
    assert n2 == 0               # one digest per org per day
    async with SessionLocal() as db:
        note = await db.scalar(select(Notification).where(
            Notification.organization_id == org,
            Notification.title == automation.DIGEST_TITLE))
        assert note is not None
        assert "pending: 1" in (note.body or "")
        assert note.link == "/dashboard/dropship"


async def test_run_dropship_tick_isolated_failures(monkeypatch):
    from app.core.database import SessionLocal
    from app.modules.dropship import automation

    async def boom(db, now=None):
        raise RuntimeError("research exploded")

    monkeypatch.setattr(automation, "refresh_due_research", boom)
    async with SessionLocal() as db:
        out = await automation.shopify_sync(db)  # sanity: still honest
    assert out["status"] == "not_configured"

    # full tick survives one job blowing up
    result = await automation.run_dropship_tick()
    assert result["research_refreshed"] == 0      # failure isolated
    assert "shopify" in result and "digests" in result
