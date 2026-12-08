"""CRM API — leads, customers, sales pipeline (org-scoped)."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import NotFound
from app.models.crm import Customer, Deal, Lead

router = APIRouter(prefix="/crm", tags=["crm"])


# ------------------------------------------------------------------ schemas
class LeadIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    company: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    source: str | None = None
    notes: str | None = None


class LeadUpdateIn(BaseModel):
    name: str | None = None
    company: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    source: str | None = None
    status: Literal["new", "contacted", "qualified", "converted", "lost"] | None = None
    notes: str | None = None
    owner_user_id: str | None = None


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    company: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    address: str | None = None
    tags: list[str] = Field(default_factory=list)
    notes: str | None = None


class CustomerUpdateIn(BaseModel):
    name: str | None = None
    company: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    address: str | None = None
    tags: list[str] | None = None
    notes: str | None = None
    owner_user_id: str | None = None


class DealIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    value: float = Field(default=0, ge=0)
    currency: str = Field(default="USD", max_length=3)
    stage: Literal["lead", "qualified", "proposal", "negotiation", "won", "lost"] = "lead"
    probability: int = Field(default=10, ge=0, le=100)
    customer_id: str | None = None
    lead_id: str | None = None
    expected_close: datetime | None = None
    notes: str | None = None


class DealUpdateIn(BaseModel):
    title: str | None = None
    value: float | None = Field(default=None, ge=0)
    stage: Literal["lead", "qualified", "proposal", "negotiation", "won", "lost"] | None = None
    probability: int | None = Field(default=None, ge=0, le=100)
    expected_close: datetime | None = None
    notes: str | None = None
    owner_user_id: str | None = None


# ------------------------------------------------------------------ leads
@router.get("/leads")
async def list_leads(
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.view"))],
    db: DbSession,
    status: str | None = None,
    q: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    query = select(Lead).where(Lead.organization_id == ctx.org_id)
    if status:
        query = query.where(Lead.status == status)
    if q:
        like = f"%{q}%"
        query = query.where(
            (Lead.name.ilike(like)) | (Lead.company.ilike(like)) | (Lead.email.ilike(like))
        )
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (
        await db.scalars(query.order_by(Lead.created_at.desc()).limit(limit).offset(offset))
    ).all()
    return {
        "total": total or 0,
        "items": [
            {
                "id": l.id, "name": l.name, "company": l.company, "email": l.email,
                "phone": l.phone, "source": l.source, "status": l.status,
                "notes": l.notes, "owner_user_id": l.owner_user_id,
                "created_at": l.created_at.isoformat() if l.created_at else None,
            }
            for l in rows
        ],
    }


@router.post("/leads", status_code=201)
async def create_lead(
    body: LeadIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.lead.manage"))],
    db: DbSession,
    background_tasks: BackgroundTasks,
) -> dict:
    lead = Lead(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        name=body.name, company=body.company, email=body.email, phone=body.phone,
        source=body.source or "manual", notes=body.notes,
        owner_user_id=ctx.user_id, created_at=datetime.now(timezone.utc),
    )
    db.add(lead)
    await record_audit(
        db, organization_id=ctx.org_id, action="crm.lead.create",
        actor_user_id=ctx.user_id, entity="lead", entity_id=lead.id,
        detail={"name": lead.name},
    )
    await db.commit()
    from app.core.scheduler import run_event_workflows

    background_tasks.add_task(run_event_workflows, ctx.org_id, "crm.lead.created")
    return {"id": lead.id, "created": True}


@router.patch("/leads/{lead_id}")
async def update_lead(
    lead_id: str,
    body: LeadUpdateIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.lead.manage"))],
    db: DbSession,
    background_tasks: BackgroundTasks,
) -> dict:
    lead = await db.scalar(
        select(Lead).where(Lead.id == lead_id, Lead.organization_id == ctx.org_id)
    )
    if not lead:
        raise NotFound("Lead")
    data = body.model_dump(exclude_none=True)
    for k, v in data.items():
        setattr(lead, k, v)
    await record_audit(
        db, organization_id=ctx.org_id, action="crm.lead.update",
        actor_user_id=ctx.user_id, entity="lead", entity_id=lead_id, detail=data,
    )
    await db.commit()
    if data:
        from app.core.scheduler import run_event_workflows

        background_tasks.add_task(run_event_workflows, ctx.org_id, "crm.lead.updated")
    return {"updated": True}


@router.post("/leads/{lead_id}/convert", status_code=201)
async def convert_lead(
    lead_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.lead.manage"))],
    db: DbSession,
) -> dict:
    lead = await db.scalar(
        select(Lead).where(Lead.id == lead_id, Lead.organization_id == ctx.org_id)
    )
    if not lead:
        raise NotFound("Lead")
    customer = Customer(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        name=lead.name, company=lead.company, email=lead.email, phone=lead.phone,
        notes=lead.notes, owner_user_id=lead.owner_user_id or ctx.user_id,
        created_at=datetime.now(timezone.utc),
    )
    lead.status = "converted"
    db.add(customer)
    await record_audit(
        db, organization_id=ctx.org_id, action="crm.lead.convert",
        actor_user_id=ctx.user_id, entity="lead", entity_id=lead_id,
        detail={"customer_id": customer.id},
    )
    await db.commit()
    return {"converted": True, "customer_id": customer.id}


@router.delete("/leads/{lead_id}")
async def delete_lead(
    lead_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.lead.manage"))],
    db: DbSession,
) -> dict:
    lead = await db.scalar(
        select(Lead).where(Lead.id == lead_id, Lead.organization_id == ctx.org_id)
    )
    if not lead:
        raise NotFound("Lead")
    await db.delete(lead)
    await record_audit(
        db, organization_id=ctx.org_id, action="crm.lead.delete",
        actor_user_id=ctx.user_id, entity="lead", entity_id=lead_id,
    )
    await db.commit()
    return {"deleted": True}


# ------------------------------------------------------------------ customers
@router.get("/customers")
async def list_customers(
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.view"))],
    db: DbSession,
    q: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    query = select(Customer).where(Customer.organization_id == ctx.org_id)
    if q:
        like = f"%{q}%"
        query = query.where(
            (Customer.name.ilike(like)) | (Customer.company.ilike(like))
            | (Customer.email.ilike(like))
        )
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (
        await db.scalars(query.order_by(Customer.created_at.desc()).limit(limit).offset(offset))
    ).all()
    return {
        "total": total or 0,
        "items": [
            {
                "id": c.id, "name": c.name, "company": c.company, "email": c.email,
                "phone": c.phone, "address": c.address,
                "tags": json.loads(c.tags) if c.tags else [],
                "notes": c.notes, "owner_user_id": c.owner_user_id,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in rows
        ],
    }


@router.post("/customers", status_code=201)
async def create_customer(
    body: CustomerIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.customer.manage"))],
    db: DbSession,
) -> dict:
    c = Customer(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        name=body.name, company=body.company, email=body.email, phone=body.phone,
        address=body.address, tags=json.dumps(body.tags), notes=body.notes,
        owner_user_id=ctx.user_id, created_at=datetime.now(timezone.utc),
    )
    db.add(c)
    await record_audit(
        db, organization_id=ctx.org_id, action="crm.customer.create",
        actor_user_id=ctx.user_id, entity="customer", entity_id=c.id,
        detail={"name": c.name},
    )
    await db.commit()
    return {"id": c.id, "created": True}


@router.patch("/customers/{customer_id}")
async def update_customer(
    customer_id: str,
    body: CustomerUpdateIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.customer.manage"))],
    db: DbSession,
) -> dict:
    c = await db.scalar(
        select(Customer).where(
            Customer.id == customer_id, Customer.organization_id == ctx.org_id
        )
    )
    if not c:
        raise NotFound("Customer")
    data = body.model_dump(exclude_none=True)
    if "tags" in data and data["tags"] is not None:
        data["tags"] = json.dumps(data["tags"])
    for k, v in data.items():
        setattr(c, k, v)
    await record_audit(
        db, organization_id=ctx.org_id, action="crm.customer.update",
        actor_user_id=ctx.user_id, entity="customer", entity_id=customer_id, detail=data,
    )
    await db.commit()
    return {"updated": True}


@router.delete("/customers/{customer_id}")
async def delete_customer(
    customer_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.customer.manage"))],
    db: DbSession,
) -> dict:
    c = await db.scalar(
        select(Customer).where(
            Customer.id == customer_id, Customer.organization_id == ctx.org_id
        )
    )
    if not c:
        raise NotFound("Customer")
    await db.delete(c)
    await record_audit(
        db, organization_id=ctx.org_id, action="crm.customer.delete",
        actor_user_id=ctx.user_id, entity="customer", entity_id=customer_id,
    )
    await db.commit()
    return {"deleted": True}


# ------------------------------------------------------------------ deals
@router.get("/deals")
async def list_deals(
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.view"))],
    db: DbSession,
    stage: str | None = None,
    limit: int = Query(default=200, ge=1, le=500),
) -> dict:
    query = select(Deal).where(Deal.organization_id == ctx.org_id)
    if stage:
        query = query.where(Deal.stage == stage)
    rows = (await db.scalars(query.order_by(Deal.updated_at.desc()).limit(limit))).all()

    pipeline: dict[str, dict] = {}
    for s in ["lead", "qualified", "proposal", "negotiation", "won", "lost"]:
        pipeline[s] = {"count": 0, "value": 0.0}
    items = []
    for d in rows:
        pipeline[d.stage]["count"] += 1
        pipeline[d.stage]["value"] += float(d.value or 0)
        items.append({
            "id": d.id, "title": d.title, "value": float(d.value or 0),
            "currency": d.currency, "stage": d.stage, "probability": d.probability,
            "customer_id": d.customer_id, "lead_id": d.lead_id,
            "expected_close": d.expected_close.isoformat() if d.expected_close else None,
            "owner_user_id": d.owner_user_id,
            "created_at": d.created_at.isoformat() if d.created_at else None,
        })
    return {"items": items, "pipeline": pipeline}


@router.post("/deals", status_code=201)
async def create_deal(
    body: DealIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.deal.manage"))],
    db: DbSession,
) -> dict:
    d = Deal(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        title=body.title, value=body.value, currency=body.currency.upper(),
        stage=body.stage, probability=body.probability,
        customer_id=body.customer_id, lead_id=body.lead_id,
        expected_close=body.expected_close, notes=body.notes,
        owner_user_id=ctx.user_id, created_at=datetime.now(timezone.utc),
    )
    db.add(d)
    await record_audit(
        db, organization_id=ctx.org_id, action="crm.deal.create",
        actor_user_id=ctx.user_id, entity="deal", entity_id=d.id,
        detail={"title": d.title, "value": float(d.value)},
    )
    await db.commit()
    return {"id": d.id, "created": True}


@router.patch("/deals/{deal_id}")
async def update_deal(
    deal_id: str,
    body: DealUpdateIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.deal.manage"))],
    db: DbSession,
) -> dict:
    d = await db.scalar(
        select(Deal).where(Deal.id == deal_id, Deal.organization_id == ctx.org_id)
    )
    if not d:
        raise NotFound("Deal")
    data = body.model_dump(exclude_none=True)
    for k, v in data.items():
        setattr(d, k, v)
    await record_audit(
        db, organization_id=ctx.org_id, action="crm.deal.update",
        actor_user_id=ctx.user_id, entity="deal", entity_id=deal_id, detail=data,
    )
    await db.commit()
    return {"updated": True}


@router.delete("/deals/{deal_id}")
async def delete_deal(
    deal_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("crm.deal.manage"))],
    db: DbSession,
) -> dict:
    d = await db.scalar(
        select(Deal).where(Deal.id == deal_id, Deal.organization_id == ctx.org_id)
    )
    if not d:
        raise NotFound("Deal")
    await db.delete(d)
    await record_audit(
        db, organization_id=ctx.org_id, action="crm.deal.delete",
        actor_user_id=ctx.user_id, entity="deal", entity_id=deal_id,
    )
    await db.commit()
    return {"deleted": True}
