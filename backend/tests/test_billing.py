"""Billing — plans, honest checkout, usage limits, tickets, licenses."""
from __future__ import annotations

import hmac
import hashlib
import json
import time


async def test_plans_seeded(client):
    r = await client.get("/api/v1/billing/plans")
    assert r.status_code == 200
    codes = {p["code"] for p in r.json()}
    assert codes == {"free", "starter", "pro", "business", "enterprise"}
    free = next(p for p in r.json() if p["code"] == "free")
    assert free["price_monthly"] == 0
    assert "seats" in free["limits"]


async def test_subscription_active_after_register(client, owner):
    h = owner["headers"]
    r = await client.get("/api/v1/billing/subscription", headers=h)
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "active"
    assert data["plan"]["code"] == "free"
    assert data["usage"]["plan"] == "free"


async def test_checkout_not_configured_honesty(client, owner):
    """No Stripe credentials → must return not_configured, never fake success."""
    h = owner["headers"]
    r = await client.post("/api/v1/billing/checkout", json={
        "plan_code": "pro", "provider": "stripe",
    }, headers=h)
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "not_configured"
    assert "No payment was attempted" in data["message"]

    r = await client.post("/api/v1/billing/checkout", json={
        "plan_code": "pro", "provider": "jazzcash",
    }, headers=h)
    data = r.json()
    assert data["status"] == "not_configured"
    assert "JazzCash" in data["message"]


async def test_change_to_paid_plan_requires_payment(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/billing/change-plan", json={
        "plan_code": "pro",
    }, headers=h)
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "payment_required"
    # plan must NOT have changed silently
    r = await client.get("/api/v1/billing/subscription", headers=h)
    assert r.json()["plan"]["code"] == "free"


async def test_cancel_subscription(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/billing/cancel", json={
        "at_period_end": True, "reason": "testing",
    }, headers=h)
    assert r.status_code == 200
    assert r.json()["status"] == "cancels_at_period_end"


async def test_stripe_webhook_rejects_bad_signature(client, owner):
    body = json.dumps({"type": "checkout.session.completed",
                       "data": {"object": {"metadata": {"organization_id": "x"}}}}).encode()
    r = await client.post(
        "/api/v1/billing/webhooks/stripe",
        content=body,
        headers={"stripe-signature": f"t={int(time.time())},v1={'0'*64}"},
    )
    # secret not configured in tests → 503; if configured → 400 invalid sig
    assert r.status_code in (400, 503)


async def test_stripe_webhook_accepts_valid_signature(client, owner, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "stripe_webhook_secret", "whsec_test")
    org_r = await client.get("/api/v1/auth/me", headers=owner["headers"])
    org_id = org_r.json()["organization"]["id"]

    payload = {
        "type": "checkout.session.completed",
        "data": {"object": {
            "id": "cs_test_123",
            "metadata": {"organization_id": org_id},
            "subscription": "sub_test_123",
        }},
    }
    body = json.dumps(payload).encode()
    t = str(int(time.time()))
    sig = hmac.new(b"whsec_test", f"{t}.".encode() + body, hashlib.sha256).hexdigest()

    r = await client.post(
        "/api/v1/billing/webhooks/stripe",
        content=body,
        headers={"stripe-signature": f"t={t},v1={sig}"},
    )
    assert r.status_code == 200
    assert r.json()["received"] is True

    # subscription updated with provider ref
    r = await client.get("/api/v1/billing/subscription", headers=owner["headers"])
    assert r.json()["provider"] == "stripe"


async def test_usage_report_shape(client, owner):
    h = owner["headers"]
    r = await client.get("/api/v1/billing/usage", headers=h)
    assert r.status_code == 200
    data = r.json()
    assert data["plan"] == "free"
    assert "ai_tokens_month" in data["metrics"]
    assert data["metrics"]["ai_tokens_month"]["limit"] == 50_000


async def test_support_tickets(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/billing/tickets", json={
        "subject": "Cannot export report",
        "body": "Export button gives an error when clicking CSV.",
        "category": "bug", "priority": "high",
    }, headers=h)
    assert r.status_code == 201
    tid = r.json()["id"]

    r = await client.post(f"/api/v1/billing/tickets/{tid}/replies",
                          json={"body": "Also happens with PDF."}, headers=h)
    assert r.status_code == 201

    r = await client.get(f"/api/v1/billing/tickets/{tid}", headers=h)
    data = r.json()
    assert len(data["replies"]) == 1
    assert data["status"] == "open"


async def test_license_issue_and_verify(client, owner):
    from app.core.config import settings

    h = owner["headers"]
    if not settings.license_secret:
        settings.license_secret = "test-license-secret"
    r = await client.post("/api/v1/billing/licenses", json={
        "edition": "pro", "seats": 10, "days": 30,
    }, headers=h)
    assert r.status_code == 201, r.text
    key = r.json()["license_key"]
    sig = r.json()["signature"]
    assert key.startswith("JX-")
    assert len(sig) == 64

    # offline verification: HMAC over payload matches signature
    import hmac as _hmac

    r = await client.get("/api/v1/billing/licenses", headers=h)
    lic = next(l for l in r.json() if l["license_key"] == key)
    raw = json.dumps(lic["payload"], sort_keys=True).encode()
    expected = _hmac.new(settings.license_secret.encode(), raw,
                         hashlib.sha256).hexdigest()
    assert _hmac.compare_digest(expected, sig)
