"""Dropshipping research + honest margin math.

Budget rule (spec §10): zero-cost wherever possible. Research uses the
free public DummyJSON catalog ONLY as labeled demo inspiration — it is
NOT live market demand, and every result carries `source=demo`. Margin
numbers are always computed from explicit inputs, never guessed.
"""
from __future__ import annotations

import logging
from typing import Any

import httpx

from app.modules.shopify import status as shopify_status  # re-export

logger = logging.getLogger(__name__)

_DEMO_URL = "https://dummyjson.com/products/search"

# static niche ideas — clearly labeled inspiration, NOT market data
NICHE_IDEAS = [
    {"title": "LED strip lights (room ambience)", "category": "home"},
    {"title": "Magnetic phone accessories", "category": "electronics"},
    {"title": "Posture-correcting wearables", "category": "health"},
    {"title": "Pet grooming gadgets", "category": "pets"},
    {"title": "Car organizer + interior", "category": "auto"},
]


def margin_snapshot(unit_cost: float, shipping: float, price: float,
                    platform_fee_pct: float = 0.0,
                    ads_cost: float = 0.0) -> dict[str, Any]:
    """Transparent margin math — every input shown, nothing assumed.

    profit = price - unit_cost - shipping - platform_fee - ads
    margin_pct = profit / price * 100 (0 when price <= 0)
    """
    fee = price * (platform_fee_pct / 100.0)
    profit = price - unit_cost - shipping - fee - ads_cost
    margin = (profit / price * 100.0) if price > 0 else 0.0
    return {
        "unit_cost_usd": round(unit_cost, 2),
        "shipping_usd": round(shipping, 2),
        "platform_fee_usd": round(fee, 2),
        "ads_cost_usd": round(ads_cost, 2),
        "selling_price_usd": round(price, 2),
        "profit_usd": round(profit, 2),
        "margin_pct": round(margin, 1),
        "meets_50_target": margin >= 50.0,
        "note": ("Computed strictly from your inputs. 50% margin is a "
                 "preference, not a promise — real fees may differ."),
    }


async def research_products(query: str, limit: int = 8) -> dict:
    """Product research with honest data labeling.

    Provider = DummyJSON public demo catalog (free, no key). It is a
    DEMO catalog: results are labeled source=demo and the note says so —
    we never present it as live market demand. If unreachable -> honest
    `unavailable` with the reason (plus the static niche ideas).
    """
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            r = await client.get(_DEMO_URL, params={"q": query, "limit": limit})
            data = r.json()
        products = data.get("products", [])[:limit]
        results = [{
            "title": p.get("title"),
            "price": p.get("price"),
            "category": p.get("category"),
            "brand": p.get("brand"),
            "rating_demo": p.get("rating"),   # DummyJSON demo rating
            "source": "demo",
            "provider": "dummyjson_demo",
            "url": f"https://dummyjson.com/products/{p.get('id')}",
        } for p in products]
        return {
            "status": "ok",
            "provider": "dummyjson_demo",
            "results": results,
            "note": ("DEMO catalog data (DummyJSON) — product ideas for "
                     "your pipeline, NOT live sales/demand figures. "
                     "Verify demand yourself before buying stock."),
        }
    except Exception as exc:  # noqa: BLE001 — honest fallback, no fakes
        logger.warning("research provider failed: %s", exc)
        return {
            "status": "unavailable",
            "provider": "none",
            "results": [],
            "note": (f"Research provider unreachable ({str(exc)[:120]}). "
                     "Static niche ideas below are inspiration only — "
                     "not market data."),
            "ideas": NICHE_IDEAS,
        }
