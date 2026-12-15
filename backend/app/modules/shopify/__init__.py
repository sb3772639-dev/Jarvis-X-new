"""Shopify integration — official Admin API, honest BLOCKED without keys.

Config (backend/.env, never exposed to the frontend):
  SHOPIFY_STORE_DOMAIN   e.g. your-store.myshopify.com (no https://)
  SHOPIFY_ADMIN_TOKEN    Admin API access token (Custom App)

Every call goes to {domain}/admin/api/{version}/... with
X-Shopify-Access-Token. Missing config -> status=not_configured with the
exact hint — we never fake products/orders/sales.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

API_VERSION = "2024-10"
_TIMEOUT = 20


def _cfg() -> tuple[str, str]:
    from app.core.config import settings
    domain = (getattr(settings, "shopify_store_domain", "") or "").strip()
    token = (getattr(settings, "shopify_admin_token", "") or "").strip()
    return domain, token


def status() -> dict[str, Any]:
    domain, token = _cfg()
    configured = bool(domain and token)
    return {
        "configured": configured,
        "store_domain": domain or None,
        "status": "configured" if configured else "not_configured",
        "hint": ("" if configured else
                 "Set SHOPIFY_STORE_DOMAIN + SHOPIFY_ADMIN_TOKEN in "
                 "backend/.env (Shopify admin -> Settings -> Apps -> "
                 "Custom app -> Admin API scopes), then restart. "
                 "Until then all Shopify features honestly report "
                 "not_configured — nothing is faked."),
        "api_version": API_VERSION,
    }


async def admin_call(method: str, path: str,
                     json_body: dict | None = None) -> dict[str, Any]:
    """Authenticated Admin API call. Returns {status, data|error} —
    never raises for expected failures, never invents data."""
    domain, token = _cfg()
    if not domain or not token:
        return {"status": "not_configured", **status()}
    url = f"https://{domain}/admin/api/{API_VERSION}/{path.lstrip('/')}"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            r = await client.request(
                method, url,
                headers={"X-Shopify-Access-Token": token,
                         "Content-Type": "application/json"},
                json=json_body)
        if r.status_code >= 400:
            detail = r.text[:300]
            logger.warning("shopify %s %s -> %s", method, path,
                           r.status_code)
            return {"status": "error", "http_status": r.status_code,
                    "error": detail,
                    "hint": ("Check SHOPIFY_ADMIN_TOKEN scopes and store "
                             "domain. No data was changed.")}
        data = r.json() if r.content else {}
        return {"status": "ok", "data": data}
    except Exception as exc:  # noqa: BLE001
        logger.warning("shopify call failed: %s", exc)
        return {"status": "error", "error": str(exc)[:300],
                "hint": "Network/store unreachable — nothing was changed."}


async def list_products(limit: int = 50) -> dict[str, Any]:
    res = await admin_call(
        "GET", f"products.json?limit={limit}&fields=id,title,handle,"
               "vendor,product_type,status,variants,images")
    return res


async def list_orders(limit: int = 50) -> dict[str, Any]:
    res = await admin_call(
        "GET", f"orders.json?limit={limit}&status=any&fields=id,name,"
               "financial_status,fulfillment_status,total_price,"
               "created_at,line_items,customer")
    return res


async def update_product(product_id: str,
                         payload: dict[str, Any]) -> dict[str, Any]:
    """Update title/description/price — approval-gated upstream by API
    design (dropship.manage permission + audit in the router)."""
    body: dict[str, Any] = {"product": {"id": int(product_id)}}
    if "title" in payload:
        body["product"]["title"] = payload["title"]
    if "description" in payload:
        body["product"]["body_html"] = payload["description"]
    if "price" in payload:
        # price updates need variant id — fetch first
        got = await admin_call(
            "GET", f"products/{product_id}.json?fields=variants")
        if got["status"] != "ok":
            return got
        variants = (got.get("data", {}).get("product", {})
                    .get("variants") or [])
        if not variants:
            return {"status": "error",
                    "error": "product has no variants to price"}
        body["product"]["variants"] = [
            {"id": variants[0]["id"], "price": str(payload["price"])}]
    return await admin_call("PUT", f"products/{product_id}.json", body)


async def inventory_levels() -> dict[str, Any]:
    res = await admin_call(
        "GET", "inventory_levels.json?limit=250"
               "&fields=location_id,inventory_item_id,available")
    return res


async def sales_report(days: int = 30) -> dict[str, Any]:
    """Sales report computed ONLY from real orders returned by Shopify."""
    res = await list_orders(limit=250)
    if res["status"] != "ok":
        return res
    orders = res["data"].get("orders", [])
    paid = [o for o in orders
            if o.get("financial_status") in ("paid", "partially_paid")]
    total = sum(float(o.get("total_price") or 0) for o in paid)
    return {
        "status": "ok",
        "orders_total": len(orders),
        "orders_paid": len(paid),
        "revenue_usd": round(total, 2),
        "currency_note": ("Sum of paid orders' total_price as reported "
                          "by Shopify (store currency). Refunds not "
                          "netted out here."),
        "fulfillment_pending": sum(
            1 for o in orders if o.get("fulfillment_status") in
            (None, "partial", "unfulfilled")),
    }
