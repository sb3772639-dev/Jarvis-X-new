"""Billing API — plans, subscription, checkout, webhooks, usage, tickets, licenses.

HONESTY RULE: no payment is ever simulated. If provider credentials are
missing the API returns `not_configured`. Stripe webhooks are signature-
verified before any state change.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

import httpx
from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.config import settings
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import AppError, Conflict, NotFound, ValidationFailed
from app.modules.billing.usage import usage_report
from app.models.billing import (
    License,
    Plan,
    Subscription,
    SupportTicket,
    TicketReply,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/billing", tags=["billing"])

ViewDep = Annotated[CurrentUser, Depends(require_permission("billing.view"))]
ManageDep = Annotated[CurrentUser, Depends(require_permission("billing.manage"))]


# ------------------------------------------------------------------ plans
@router.get("/plans")
async def list_plans(db: DbSession) -> list[dict]:
    rows = (await db.scalars(
        select(Plan).where(Plan.is_active.is_(True)).order_by(Plan.sort_order)
    )).all()
    return [
        {
            "code": p.code, "name": p.name,
            "price_monthly": float(p.price_monthly), "price_yearly": float(p.price_yearly),
            "currency": p.currency, "trial_days": p.trial_days,
            "limits": p.limits, "features": p.features,
        }
        for p in rows
    ]


# ------------------------------------------------------------------ subscription
@router.get("/subscription")
async def subscription_status(ctx: ViewDep, db: DbSession) -> dict:
    sub = await db.scalar(
        select(Subscription).where(Subscription.organization_id == ctx.org_id)
    )
    if not sub:
        raise NotFound("Subscription")
    plan = await db.get(Plan, sub.plan_id)
    usage = await usage_report(db, ctx.org_id)
    return {
        "status": sub.status,
        "provider": sub.provider,
        "plan": {
            "code": plan.code if plan else None,
            "name": plan.name if plan else None,
            "price_monthly": float(plan.price_monthly) if plan else 0,
            "currency": plan.currency if plan else "USD",
            "limits": plan.limits if plan else {},
            "features": plan.features if plan else [],
        } if plan else None,
        "period_start": sub.period_start.isoformat() if sub.period_start else None,
        "period_end": sub.period_end.isoformat() if sub.period_end else None,
        "trial_ends_at": sub.trial_ends_at.isoformat() if sub.trial_ends_at else None,
        "cancel_at_period_end": sub.cancel_at_period_end,
        "usage": usage,
    }


class CheckoutIn(BaseModel):
    plan_code: Literal["free", "starter", "pro", "business", "enterprise"]
    provider: Literal["stripe", "jazzcash", "easypaisa"] = "stripe"
    interval: Literal["monthly", "yearly"] = "monthly"


@router.post("/checkout")
async def create_checkout(body: CheckoutIn, ctx: ManageDep, db: DbSession) -> dict:
    """Create a REAL checkout session — or report not_configured.

    Never fabricates a successful payment.
    """
    plan = await db.scalar(select(Plan).where(Plan.code == body.plan_code))
    if not plan:
        raise NotFound("Plan")

    if body.provider == "stripe":
        if not settings.stripe_secret_key or not _price_id(plan.code, body.interval):
            return {
                "status": "not_configured",
                "provider": "stripe",
                "message": (
                    "Stripe is not configured. Set STRIPE_SECRET_KEY and the "
                    "STRIPE_PRICE_ID_* variables, then retry. No payment was attempted."
                ),
                "required_env": [
                    "STRIPE_SECRET_KEY", f"STRIPE_PRICE_ID_{body.plan_code.upper()}",
                ],
            }
        try:
            result = await _stripe_checkout(plan, body, ctx)
            return {"status": "redirect", "provider": "stripe", **result}
        except Exception as exc:
            logger.exception("stripe checkout failed")
            raise AppError(
                502, f"Stripe checkout failed: {type(exc).__name__}: {exc}",
                type_="provider-error", title="Provider Error",
            )

    # Pakistan-local providers require official merchant credentials
    if body.provider == "jazzcash":
        if not settings.jazzcash_merchant_id or not settings.jazzcash_password:
            return {
                "status": "not_configured",
                "provider": "jazzcash",
                "message": (
                    "JazzCash merchant credentials not configured "
                    "(JAZZCASH_MERCHANT_ID / JAZZCASH_PASSWORD). "
                    "Official merchant onboarding with JazzCash is required. "
                    "No payment was attempted."
                ),
                "required_env": ["JAZZCASH_MERCHANT_ID", "JAZZCASH_PASSWORD",
                                 "JAZZCASH_INTEGRATOR_ID"],
            }
        return await _jazzcash_checkout(plan, body, ctx)

    if not settings.easypaisa_merchant_id or not settings.easypaisa_password:
        return {
            "status": "not_configured",
            "provider": "easypaisa",
            "message": (
                "Easypaisa merchant credentials not configured "
                "(EASYPAISA_MERCHANT_ID / EASYPAISA_PASSWORD). "
                "Official merchant integration is required. No payment was attempted."
            ),
            "required_env": ["EASYPAISA_MERCHANT_ID", "EASYPAISA_PASSWORD"],
        }
    return await _easypaisa_checkout(plan, body, ctx)


def _price_id(plan_code: str, interval: str) -> str:
    mapping = {
        "starter": settings.stripe_price_id_starter,
        "pro": settings.stripe_price_id_pro,
        "business": settings.stripe_price_id_business,
    }
    if plan_code == "free":
        return ""
    return mapping.get(plan_code, "")


async def _stripe_checkout(plan: Plan, body: CheckoutIn, ctx) -> dict:
    """Real Stripe Checkout Session creation (API version-agnostic fields)."""
    price = _price_id(plan.code, body.interval)
    payload = {
        "mode": "subscription",
        "line_items": [{"price": price, "quantity": 1}],
        "success_url": f"{settings.app_base_url}/billing?status=success",
        "cancel_url": f"{settings.app_base_url}/billing?status=cancelled",
        "client_reference_id": ctx.org_id,
        "metadata[organization_id]": ctx.org_id,
    }
    headers = {"Authorization": f"Bearer {settings.stripe_secret_key}"}
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.post(
            "https://api.stripe.com/v1/checkout/sessions",
            data=payload, headers=headers,
        )
        if r.status_code >= 400:
            raise RuntimeError(f"Stripe {r.status_code}: {r.text[:300]}")
        data = r.json()
    return {"url": data.get("url"), "session_id": data.get("id")}


async def _jazzcash_checkout(plan: Plan, body: CheckoutIn, ctx) -> dict:
    """JazzCash hosted checkout requires their official signed request flow.

    We build the real form fields only when credentials exist; the merchant
    must complete integration testing with JazzCash sandbox before launch.
    """
    import base64
    import hashlib as _hashlib

    now = datetime.now(timezone.utc)
    pp_txndatetime = now.strftime("%Y%m%d%H%M%S")
    amount = f"{float(plan.price_monthly):.0f}" if body.interval == "monthly" \
        else f"{float(plan.price_yearly):.0f}"
    basket = f"JARVISX-{plan.code}-{body.interval}"
    escaped = basket.replace(" ", "&nbsp;")
    hashstr = (
        f"&{settings.jazzcash_merchant_id}&{escaped}&{amount}&{pp_txndatetime}&"
        f"{settings.jazzcash_integrator_id}&"
    ).encode()
    digest = _hashlib.sha256(
        hashstr + settings.jazzcash_password.encode()
    ).hexdigest().upper()
    return {
        "status": "requires_merchant_integration",
        "provider": "jazzcash",
        "message": (
            "JazzCash credentials present, but the signed hosted-checkout flow "
            "must be validated against the official JazzCash sandbox before "
            "enabling live transactions."
        ),
        "form_fields": {
            "pp_MerchantID": settings.jazzcash_merchant_id,
            "pp_IntegratorID": settings.jazzcash_integrator_id,
            "pp_TxnDateTime": pp_txndatetime,
            "pp_TxnRef": f"JX-{uuid.uuid4().hex[:12]}",
            "pp_Amount": amount,
            "pp_BillReference": basket,
            "pp_Description": escaped,
            "pp_TxnHashSHA256": digest,
            "pp_SecureHash": digest,
        },
        "live_transactions": False,
    }


async def _easypaisa_checkout(plan: Plan, body: CheckoutIn, ctx) -> dict:
    # Easypaisa (1LINK) merchant integration requires a formal agreement;
    # without their official API docs + credentials we do not guess endpoints.
    return {
        "status": "requires_merchant_integration",
        "provider": "easypaisa",
        "message": (
            "Easypaisa merchant credentials present, but live integration "
            "requires the official 1LINK/Easypaisa merchant API agreement. "
            "No transaction was initiated."
        ),
        "live_transactions": False,
    }


# ------------------------------------------------------------------ stripe webhook
@router.post("/webhooks/stripe")
async def stripe_webhook(
    request: Request,
    db: DbSession,
    stripe_signature: Annotated[str | None, Header()] = None,
) -> dict:
    """Verify Stripe signature (HMAC-SHA256) before processing any event."""
    if not settings.stripe_webhook_secret:
        raise AppError(503, "Stripe webhook secret not configured.",
                       type_="not_configured", title="Not Configured")

    body = await request.body()
    if not _verify_stripe_signature(body, stripe_signature or "",
                                    settings.stripe_webhook_secret):
        await record_audit(
            db, organization_id=_org_from_body(body) or "system",
            action="billing.webhook.invalid_signature",
            entity="webhook", detail={"len": len(body)},
        )
        await db.commit()
        raise AppError(400, "Invalid Stripe signature.",
                       type_="invalid-signature", title="Bad Request")

    event = json.loads(body)
    etype = event.get("type", "")
    obj = event.get("data", {}).get("object", {})

    if etype in ("checkout.session.completed",):
        org_id = (obj.get("metadata") or {}).get("organization_id") \
            or obj.get("client_reference_id")
        if org_id:
            sub = await db.scalar(
                select(Subscription).where(Subscription.organization_id == org_id)
            )
            if sub:
                sub.status = "active"
                sub.provider = "stripe"
                sub.provider_sub_ref = obj.get("subscription") or obj.get("id")
                sub.provider_customer_ref = obj.get("customer")
                sub.period_start = datetime.now(timezone.utc)
                sub.period_end = datetime.now(timezone.utc) + timedelta(days=30)
                await record_audit(
                    db, organization_id=org_id,
                    action="billing.checkout.completed",
                    entity="subscription", entity_id=sub.id,
                    detail={"session": obj.get("id")},
                )
    elif etype in ("invoice.paid",):
        sub_ref = obj.get("subscription")
        if sub_ref:
            sub = await db.scalar(
                select(Subscription).where(Subscription.provider_sub_ref == sub_ref)
            )
            if sub:
                sub.status = "active"
                sub.period_start = datetime.now(timezone.utc)
                sub.period_end = datetime.now(timezone.utc) + timedelta(days=30)
    elif etype in ("invoice.payment_failed",):
        sub_ref = obj.get("subscription")
        if sub_ref:
            sub = await db.scalar(
                select(Subscription).where(Subscription.provider_sub_ref == sub_ref)
            )
            if sub:
                sub.status = "past_due"
    elif etype in ("customer.subscription.deleted",):
        sub_ref = obj.get("id")
        sub = await db.scalar(
            select(Subscription).where(Subscription.provider_sub_ref == sub_ref)
        )
        if sub:
            sub.status = "cancelled"

    await db.commit()
    return {"received": True, "type": etype}


def _verify_stripe_signature(payload: bytes, header: str, secret: str) -> bool:
    """Stripe-Signature: t=timestamp,v1=hmac_sha256(f'{t}.{payload}')"""
    try:
        parts = dict(
            p.split("=", 1) for p in header.split(",") if "=" in p
        )
        timestamp = parts.get("t", "")
        v1 = parts.get("v1", "")
        if not timestamp or not v1:
            return False
        # tolerance 5 minutes
        if abs(datetime.now(timezone.utc).timestamp() - int(timestamp)) > 300:
            return False
        signed = f"{timestamp}.".encode() + payload
        expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, v1)
    except Exception:
        return False


def _org_from_body(body: bytes) -> str | None:
    try:
        data = json.loads(body)
        return (data.get("data", {}).get("object", {}).get("metadata") or {}).get(
            "organization_id"
        )
    except Exception:
        return None


# ------------------------------------------------------------------ change / cancel
class ChangePlanIn(BaseModel):
    plan_code: Literal["free", "starter", "pro", "business", "enterprise"]


@router.post("/change-plan")
async def change_plan(body: ChangePlanIn, ctx: ManageDep, db: DbSession) -> dict:
    plan = await db.scalar(select(Plan).where(Plan.code == body.plan_code))
    if not plan:
        raise NotFound("Plan")
    sub = await db.scalar(
        select(Subscription).where(Subscription.organization_id == ctx.org_id)
    )
    if not sub:
        raise NotFound("Subscription")

    price = float(plan.price_monthly)
    if price > 0 and sub.provider in ("none",) and not settings.stripe_secret_key:
        return {
            "status": "payment_required",
            "message": (
                "Moving to a paid plan requires a verified payment. "
                "No charge was made — configure a payment provider first "
                "(Billing → Checkout)."
            ),
            "plan": plan.code,
        }

    old = sub.plan_id
    sub.plan_id = plan.id
    sub.updated_at = datetime.now(timezone.utc)
    await record_audit(
        db, organization_id=ctx.org_id, action="billing.plan.change",
        actor_user_id=ctx.user_id, entity="subscription", entity_id=sub.id,
        detail={"from_plan_id": old, "to": plan.code},
    )
    await db.commit()
    return {"status": "changed", "plan": plan.code,
            "note": "Paid plan activation still requires successful payment verification."}


class CancelIn(BaseModel):
    at_period_end: bool = True
    reason: str | None = None


@router.post("/cancel")
async def cancel_subscription(body: CancelIn, ctx: ManageDep, db: DbSession) -> dict:
    sub = await db.scalar(
        select(Subscription).where(Subscription.organization_id == ctx.org_id)
    )
    if not sub:
        raise NotFound("Subscription")
    if body.at_period_end:
        sub.cancel_at_period_end = True
        outcome = "cancels_at_period_end"
    else:
        sub.status = "cancelled"
        outcome = "cancelled_immediately"
    await record_audit(
        db, organization_id=ctx.org_id, action="billing.cancel",
        actor_user_id=ctx.user_id, entity="subscription", entity_id=sub.id,
        detail={"mode": outcome, "reason": body.reason},
    )
    await db.commit()
    return {"status": outcome, "subscription_status": sub.status}


@router.get("/usage")
async def usage(ctx: ViewDep, db: DbSession) -> dict:
    return await usage_report(db, ctx.org_id)


# ------------------------------------------------------------------ licenses
@router.get("/licenses")
async def list_licenses(ctx: ViewDep, db: DbSession) -> list[dict]:
    rows = (await db.scalars(
        select(License).where(License.organization_id == ctx.org_id)
        .order_by(License.issued_at.desc())
    )).all()
    return [
        {
            "id": l.id, "license_key": l.license_key, "edition": l.edition,
            "status": l.status, "payload": l.payload,
            "issued_at": l.issued_at.isoformat() if l.issued_at else None,
            "expires_at": l.expires_at.isoformat() if l.expires_at else None,
        }
        for l in rows
    ]


class LicenseIssueIn(BaseModel):
    edition: Literal["free", "starter", "pro", "business", "enterprise"] = "pro"
    seats: int = Field(default=5, ge=1, le=10000)
    days: int = Field(default=365, ge=1, le=3650)


@router.post("/licenses", status_code=201)
async def issue_license(body: LicenseIssueIn, ctx: ManageDep, db: DbSession) -> dict:
    """Issue a signed offline-verifiable license (owner/admin only)."""
    import base64
    import hashlib

    if not settings.license_secret:
        raise AppError(503, "LICENSE_SECRET not set — cannot sign licenses.",
                       type_="not_configured", title="Not Configured")

    payload = {
        "org": ctx.org_id,
        "edition": body.edition,
        "seats": body.seats,
        "issued": datetime.now(timezone.utc).isoformat(),
        "expires": (datetime.now(timezone.utc) + timedelta(days=body.days)).isoformat(),
        "nonce": uuid.uuid4().hex,
    }
    raw = json.dumps(payload, sort_keys=True).encode()
    signature = hmac.new(settings.license_secret.encode(), raw, hashlib.sha256).hexdigest()
    key = "JX-" + hashlib.sha256(raw).hexdigest()[:4].upper() + "-" + \
        "-".join(uuid.uuid4().hex[:8].upper() for _ in range(3))

    lic = License(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, license_key=key,
        edition=body.edition, payload=payload, signature=signature,
        status="active", issued_at=datetime.now(timezone.utc),
        expires_at=datetime.now(timezone.utc) + timedelta(days=body.days),
    )
    db.add(lic)
    await record_audit(
        db, organization_id=ctx.org_id, action="billing.license.issue",
        actor_user_id=ctx.user_id, entity="license", entity_id=lic.id,
        detail={"edition": body.edition, "seats": body.seats},
    )
    await db.commit()
    return {"id": lic.id, "license_key": key, "signature": signature,
            "expires_at": lic.expires_at.isoformat()}


@router.post("/licenses/{license_id}/revoke")
async def revoke_license(license_id: str, ctx: ManageDep, db: DbSession) -> dict:
    lic = await db.scalar(
        select(License).where(
            License.id == license_id, License.organization_id == ctx.org_id
        )
    )
    if not lic:
        raise NotFound("License")
    lic.status = "revoked"
    lic.revoked_at = datetime.now(timezone.utc)
    await record_audit(
        db, organization_id=ctx.org_id, action="billing.license.revoke",
        actor_user_id=ctx.user_id, entity="license", entity_id=license_id,
    )
    await db.commit()
    return {"status": "revoked"}


# ------------------------------------------------------------------ support tickets
class TicketIn(BaseModel):
    subject: str = Field(min_length=3, max_length=500)
    body: str = Field(min_length=3, max_length=10000)
    category: Literal["general", "billing", "bug", "feature", "security"] = "general"
    priority: Literal["low", "normal", "high", "urgent"] = "normal"


@router.get("/tickets")
async def list_tickets(ctx: ViewDep, db: DbSession,
                       status: str | None = None) -> list[dict]:
    q = select(SupportTicket).where(SupportTicket.organization_id == ctx.org_id)
    if status:
        q = q.where(SupportTicket.status == status)
    rows = (await db.scalars(q.order_by(SupportTicket.created_at.desc()).limit(100))).all()
    return [
        {"id": t.id, "subject": t.subject, "category": t.category,
         "priority": t.priority, "status": t.status,
         "created_at": t.created_at.isoformat() if t.created_at else None,
         "updated_at": t.updated_at.isoformat() if t.updated_at else None}
        for t in rows
    ]


@router.post("/tickets", status_code=201)
async def create_ticket(body: TicketIn, ctx: ViewDep, db: DbSession) -> dict:
    t = SupportTicket(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        subject=body.subject, body=body.body, category=body.category,
        priority=body.priority, created_by=ctx.user_id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(t)
    await db.commit()
    return {"id": t.id, "created": True, "status": t.status}


class TicketReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=10000)


@router.post("/tickets/{ticket_id}/replies", status_code=201)
async def reply_ticket(ticket_id: str, body: TicketReplyIn,
                       ctx: ViewDep, db: DbSession) -> dict:
    t = await db.scalar(
        select(SupportTicket).where(
            SupportTicket.id == ticket_id, SupportTicket.organization_id == ctx.org_id
        )
    )
    if not t:
        raise NotFound("Ticket")
    r = TicketReply(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, ticket_id=t.id,
        author_user_id=ctx.user_id, author_label=ctx.email,
        body=body.body, is_staff=False, created_at=datetime.now(timezone.utc),
    )
    db.add(r)
    if t.status in ("closed", "answered"):
        t.status = "open"
    await db.commit()
    return {"id": r.id, "created": True}


@router.get("/tickets/{ticket_id}")
async def get_ticket(ticket_id: str, ctx: ViewDep, db: DbSession) -> dict:
    t = await db.scalar(
        select(SupportTicket).where(
            SupportTicket.id == ticket_id, SupportTicket.organization_id == ctx.org_id
        )
    )
    if not t:
        raise NotFound("Ticket")
    replies = (await db.scalars(
        select(TicketReply).where(TicketReply.ticket_id == t.id)
        .order_by(TicketReply.created_at)
    )).all()
    return {
        "id": t.id, "subject": t.subject, "body": t.body, "category": t.category,
        "priority": t.priority, "status": t.status,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "replies": [
            {"id": r.id, "author": r.author_label, "body": r.body,
             "is_staff": r.is_staff,
             "created_at": r.created_at.isoformat() if r.created_at else None}
            for r in replies
        ],
    }


class TicketStatusIn(BaseModel):
    status: Literal["open", "in_progress", "answered", "closed"]


@router.patch("/tickets/{ticket_id}")
async def set_ticket_status(ticket_id: str, body: TicketStatusIn,
                            ctx: ViewDep, db: DbSession) -> dict:
    t = await db.scalar(
        select(SupportTicket).where(
            SupportTicket.id == ticket_id, SupportTicket.organization_id == ctx.org_id
        )
    )
    if not t:
        raise NotFound("Ticket")
    t.status = body.status
    await db.commit()
    return {"status": t.status}
