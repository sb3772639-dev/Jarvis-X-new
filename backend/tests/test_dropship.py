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
