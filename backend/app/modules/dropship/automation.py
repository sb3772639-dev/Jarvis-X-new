"""Dropshipping automation — the scheduled work JARVIS does unattended.

Called from app.core.scheduler.tick(). Three jobs, all honest:

1. research refresh — queries the user flagged `auto_refresh` are re-run
   at most once per 24h (newest flagged query per org). Results stay
   labeled `demo` (DummyJSON): a refresh never upgrades demo data into
   "market data".
2. Shopify sync — ONLY runs when SHOPIFY_* keys exist (otherwise it
   reports not_configured and does zero network work): pushes `selected`
   products that have no shopify id yet, and pulls new Shopify orders
   into drop_orders with the real numbers Shopify reports. Pulled orders
   never become `fulfilled` directly (spec §10 needs human confirmation)
   — Shopify-fulfilled ones become `shipped` with the real tracking.
3. pending-order digest — one notification per org per day listing how
   many orders still await supplier ordering (actionable, deduped).

Emergency stop: every per-org job checks EmergencyStop first — when the
org is stopped, refresh / push / digest are skipped (logged), exactly
like scheduled workflows.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

logger = logging.getLogger(__name__)

RESEARCH_MIN_AGE = timedelta(hours=24)
DIGEST_TITLE = "📦 Dropship orders waiting on you"
OPEN_ORDER_STATUSES = ("pending", "ordered_from_supplier")


def _aware(dt: datetime | None) -> datetime | None:
    """SQLite returns naive UTC timestamps — normalize before compare."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def _stopped(db, org_id: str) -> bool:
    from app.models.work import EmergencyStop

    stop = await db.get(EmergencyStop, org_id)
    return bool(stop and stop.active)


async def refresh_due_research(db, now: datetime | None = None) -> int:
    """Re-run the newest `auto_refresh` research query per org when it
    is older than 24h. Returns how many refresh rows were created."""
    from app.core.audit import record_audit
    from app.models.dropship import DropResearchQuery
    from app.modules.dropship import research_products

    now = now or datetime.now(timezone.utc)
    rows = (await db.scalars(
        select(DropResearchQuery)
        .where(DropResearchQuery.auto_refresh.is_(True))
        .order_by(DropResearchQuery.created_at.desc())
    )).all()

    latest_by_org: dict[str, DropResearchQuery] = {}
    for r in rows:  # newest-first -> first occurrence wins per org
        latest_by_org.setdefault(r.organization_id, r)

    created = 0
    for org_id, r in latest_by_org.items():
        if await _stopped(db, org_id):
            logger.info("dropship research refresh skipped (org %s): "
                        "emergency stop", org_id)
            continue
        age = now - (_aware(r.created_at) or now)
        if age < RESEARCH_MIN_AGE:
            continue
        result = await research_products(r.query, limit=8)
        db.add(DropResearchQuery(
            id=str(uuid.uuid4()), organization_id=org_id,
            query=r.query, provider=result.get("provider", "none"),
            result_count=len(result.get("results", [])),
            note=result.get("note"), results=result.get("results"),
            auto_refresh=True,
        ))
        await record_audit(
            db, organization_id=org_id,
            action="dropship.research.auto_refresh",
            actor_user_id=None, entity="drop_research", entity_id=r.id,
            detail={"query": r.query,
                    "provider": result.get("provider", "none"),
                    "count": len(result.get("results", []))},
        )
        created += 1
        logger.info("dropship research auto-refresh: %r -> %d results",
                    r.query, len(result.get("results", [])))
    if created:
        await db.commit()
    return created


async def shopify_sync(db, now: datetime | None = None) -> dict:
    """Push selected products + pull new orders when keys exist.

    Returns honest counters; when SHOPIFY_* keys are missing this makes
    NO network calls and reports status=not_configured.
    """
    from app.core.audit import record_audit
    from app.models.dropship import DropOrder, DropProduct
    from app.modules import shopify

    st = shopify.status()
    if not st.get("configured"):
        return {"status": "not_configured", "pushed": 0, "pulled": 0,
                "hint": st.get("hint")}

    pushed = 0

    # --- push: selected products without a shopify id -------------
    candidates = (await db.scalars(
        select(DropProduct).where(
            DropProduct.status == "selected",
            DropProduct.shopify_product_id.is_(None),
        )
    )).all()
    for p in candidates:
        if await _stopped(db, p.organization_id):
            continue
        payload = {"product": {
            "title": p.title,
            "body_html": p.description or "",
            "product_type": p.category or "dropship",
            "status": "draft",  # never auto-publish — owner reviews
            "variants": [{"price": f"{p.selling_price_usd:.2f}",
                          "sku": p.id[:32]}],
        }}
        res = await shopify.admin_call("POST", "products.json", payload)
        if res.get("status") == "ok":
            new_id = str(((res.get("data") or {}).get("product") or {})
                         .get("id") or "")
            if new_id:
                p.shopify_product_id = new_id
                p.status = "listed"
                pushed += 1
                await record_audit(
                    db, organization_id=p.organization_id,
                    action="dropship.shopify.product_push",
                    actor_user_id=None, entity="drop_product",
                    entity_id=p.id,
                    detail={"shopify_product_id": new_id,
                            "title": p.title})
        else:
            logger.warning("shopify push failed for %s: %s",
                           p.id, res.get("error") or res.get("status"))

    # --- pull: Shopify orders not yet in drop_orders --------------
    # One global Shopify store (env keys) -> orders belong to the org
    # that has pushed the most products to it. No linked products yet
    # -> honest skip (nothing to attribute the orders to).
    pulled = 0
    linked_org, linked_count = None, 0
    per_org = (await db.execute(
        select(DropProduct.organization_id, func.count())
        .where(DropProduct.shopify_product_id.is_not(None))
        .group_by(DropProduct.organization_id)
    )).all()
    for org_id, cnt in per_org:
        if cnt > linked_count:
            linked_org, linked_count = org_id, cnt

    if linked_org is None:
        return {"status": "configured", "pushed": pushed, "pulled": 0,
                "note": "no products linked to Shopify yet — orders "
                        "not attributed to any org"}

    res = await shopify.list_orders(limit=50)
    if res.get("status") == "ok":
        known = set((await db.scalars(
            select(DropOrder.shopify_order_id).where(
                DropOrder.shopify_order_id.is_not(None))
        )).all())
        for o in (res.get("data") or {}).get("orders", [])[:50]:
            oid = str(o.get("id") or "")
            if not oid or oid in known:
                continue
            if await _stopped(db, linked_org):
                break
            items = o.get("line_items") or []
            qty = sum(int(i.get("quantity") or 0) for i in items)
            title = ((items[0].get("title") if items else None)
                     or o.get("name") or "Shopify order")
            try:
                total = float(o.get("total_price") or 0)
            except (TypeError, ValueError):
                total = 0.0
            tracking = None
            for f in (o.get("fulfillments") or []):
                tracking = f.get("tracking_number") or tracking
            customer = o.get("customer") or {}
            # spec §10: `fulfilled` needs human confirmation — a Shopify
            # fulfillment only proves a shipment exists -> `shipped`.
            status = ("shipped"
                      if o.get("fulfillment_status") == "fulfilled"
                      else "pending")
            name = str(customer.get("first_name") or "").strip()
            last = str(customer.get("last_name") or "").strip()
            full = (f"{name} {last}".strip() or None)
            db.add(DropOrder(
                id=str(uuid.uuid4()), organization_id=linked_org,
                order_number=str(o.get("name") or oid)[:40],
                product_title=str(title)[:400], qty=max(qty, 1),
                selling_price_usd=total, status=status,
                fulfillment_confirmed=False,
                tracking_number=(str(tracking)[:120]
                                 if tracking else None),
                shopify_order_id=oid[:40],
                customer_name=(full[:255] if full else None),
                customer_email=(str(customer.get("email") or "")[:320]
                                or None),
                notes=(f"pulled from Shopify (financial_status="
                       f"{o.get('financial_status')}, fulfillment="
                       f"{o.get('fulfillment_status')})"),
            ))
            known.add(oid)
            pulled += 1
        if pushed or pulled:
            await db.commit()

    return {"status": "configured", "pushed": pushed, "pulled": pulled}


async def pending_order_digest(db, now: datetime | None = None) -> int:
    """One notification per org per day while orders await supplier
    ordering. Deduped by (org, title, current UTC day)."""
    from app.models.dropship import DropOrder
    from app.models.notifications import Notification
    from app.modules.notifications import notify

    now = now or datetime.now(timezone.utc)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    orgs = (await db.scalars(
        select(DropOrder.organization_id)
        .where(DropOrder.status.in_(OPEN_ORDER_STATUSES))
        .distinct()
    )).all()

    sent = 0
    for org_id in orgs:
        if await _stopped(db, org_id):
            continue
        counts = (await db.execute(
            select(DropOrder.status, func.count())
            .where(DropOrder.organization_id == org_id,
                   DropOrder.status.in_(OPEN_ORDER_STATUSES))
            .group_by(DropOrder.status)
        )).all()
        if not counts:
            continue
        existing = await db.scalar(
            select(Notification.id).where(
                Notification.organization_id == org_id,
                Notification.title == DIGEST_TITLE,
                Notification.created_at >= day_start).limit(1))
        if existing:
            continue
        body = (" · ".join(f"{s}: {n}" for s, n in counts)
                + " — supplier ko order karna baqi hai.")
        await notify(db, organization_id=org_id, kind="info",
                     title=DIGEST_TITLE, body=body,
                     link="/dashboard/dropship")
        sent += 1
    if sent:
        await db.commit()
    return sent


async def run_dropship_tick(now: datetime | None = None) -> dict:
    """Scheduler entry point. Each job is isolated: one failure must not
    stop the others (and never the scheduler loop itself)."""
    now = now or datetime.now(timezone.utc)
    out: dict = {"at": now.isoformat()}
    from app.core.database import SessionLocal

    async with SessionLocal() as db:
        try:
            out["research_refreshed"] = await refresh_due_research(db, now)
        except Exception:  # noqa: BLE001
            await db.rollback()
            logger.exception("dropship research refresh failed")
            out["research_refreshed"] = 0
        try:
            out["shopify"] = await shopify_sync(db, now)
        except Exception:  # noqa: BLE001
            await db.rollback()
            logger.exception("dropship shopify sync failed")
            out["shopify"] = {"status": "error"}
        try:
            out["digests"] = await pending_order_digest(db, now)
        except Exception:  # noqa: BLE001
            await db.rollback()
            logger.exception("dropship digest failed")
            out["digests"] = 0
    return out
