"""Finance API — invoices, quotations, financial summaries (org-scoped)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.models.finance import Invoice, Quotation

router = APIRouter(prefix="/finance", tags=["finance"])


class LineItem(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    qty: float = Field(default=1, gt=0)
    unit_price: float = Field(default=0, ge=0)


class InvoiceIn(BaseModel):
    customer_name: str | None = None
    customer_id: str | None = None
    issue_date: date
    due_date: date | None = None
    items: list[LineItem] = Field(min_length=1)
    tax_rate: float = Field(default=0, ge=0, le=100)
    currency: str = Field(default="USD", max_length=3)
    notes: str | None = None
    status: Literal["draft", "sent"] = "draft"


class InvoiceUpdateIn(BaseModel):
    status: Literal["draft", "sent", "paid", "overdue", "cancelled"] | None = None
    due_date: date | None = None
    notes: str | None = None


class QuotationIn(BaseModel):
    customer_name: str | None = None
    customer_id: str | None = None
    issue_date: date
    valid_until: date | None = None
    items: list[LineItem] = Field(min_length=1)
    tax_rate: float = Field(default=0, ge=0, le=100)
    currency: str = Field(default="USD", max_length=3)
    notes: str | None = None


def _compute(items: list[LineItem], tax_rate: float) -> tuple[float, float, float]:
    subtotal = round(sum(i.qty * i.unit_price for i in items), 2)
    tax_amount = round(subtotal * tax_rate / 100.0, 2)
    return subtotal, tax_amount, round(subtotal + tax_amount, 2)


async def _next_number(db, org_id: str, prefix: str, model) -> str:
    count = await db.scalar(
        select(func.count()).select_from(
            select(model).where(model.organization_id == org_id).subquery()
        )
    )
    return f"{prefix}-{datetime.now(timezone.utc).year}-{(count or 0) + 1:05d}"


def _inv_dict(i: Invoice) -> dict:
    return {
        "id": i.id, "number": i.number, "customer_name": i.customer_name,
        "customer_id": i.customer_id,
        "issue_date": i.issue_date.isoformat(),
        "due_date": i.due_date.isoformat() if i.due_date else None,
        "status": i.status, "items": i.items,
        "subtotal": float(i.subtotal), "tax_rate": float(i.tax_rate),
        "tax_amount": float(i.tax_amount), "total": float(i.total),
        "currency": i.currency, "notes": i.notes,
        "created_at": i.created_at.isoformat() if i.created_at else None,
    }


# ------------------------------------------------------------------ invoices
@router.get("/invoices")
async def list_invoices(
    ctx: Annotated[CurrentUser, Depends(require_permission("finance.view"))],
    db: DbSession,
    status: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    q = select(Invoice).where(Invoice.organization_id == ctx.org_id)
    if status:
        q = q.where(Invoice.status == status)
    total = await db.scalar(select(func.count()).select_from(q.subquery()))
    rows = (await db.scalars(q.order_by(Invoice.created_at.desc()).limit(limit).offset(offset))).all()
    return {"total": total or 0, "items": [_inv_dict(i) for i in rows]}


@router.post("/invoices", status_code=201)
async def create_invoice(
    body: InvoiceIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("finance.invoice.manage"))],
    db: DbSession,
) -> dict:
    subtotal, tax_amount, total = _compute(body.items, body.tax_rate)
    number = await _next_number(db, ctx.org_id, "INV", Invoice)
    inv = Invoice(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, number=number,
        customer_name=body.customer_name, customer_id=body.customer_id,
        issue_date=body.issue_date, due_date=body.due_date, status=body.status,
        items=[i.model_dump() for i in body.items],
        subtotal=subtotal, tax_rate=body.tax_rate, tax_amount=tax_amount,
        total=total, currency=body.currency.upper(), notes=body.notes,
        created_by=ctx.user_id, created_at=datetime.now(timezone.utc),
    )
    db.add(inv)
    await record_audit(
        db, organization_id=ctx.org_id, action="finance.invoice.create",
        actor_user_id=ctx.user_id, entity="invoice", entity_id=inv.id,
        detail={"number": number, "total": total, "currency": inv.currency},
    )
    await db.commit()
    return {"id": inv.id, "number": number, "total": total, "created": True}


@router.patch("/invoices/{invoice_id}")
async def update_invoice(
    invoice_id: str,
    body: InvoiceUpdateIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("finance.invoice.manage"))],
    db: DbSession,
) -> dict:
    inv = await db.scalar(
        select(Invoice).where(
            Invoice.id == invoice_id, Invoice.organization_id == ctx.org_id
        )
    )
    if not inv:
        raise NotFound("Invoice")
    data = body.model_dump(exclude_none=True)
    if data.get("status") == "paid" and inv.status == "cancelled":
        raise ValidationFailed("A cancelled invoice cannot be marked paid.")
    for k, v in data.items():
        setattr(inv, k, v)
    await record_audit(
        db, organization_id=ctx.org_id, action="finance.invoice.update",
        actor_user_id=ctx.user_id, entity="invoice", entity_id=invoice_id, detail=data,
    )
    await db.commit()
    return {"updated": True, "invoice": _inv_dict(inv)}


@router.delete("/invoices/{invoice_id}")
async def delete_invoice(
    invoice_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("finance.invoice.manage"))],
    db: DbSession,
) -> dict:
    inv = await db.scalar(
        select(Invoice).where(
            Invoice.id == invoice_id, Invoice.organization_id == ctx.org_id
        )
    )
    if not inv:
        raise NotFound("Invoice")
    if inv.status in ("sent", "paid"):
        raise ValidationFailed("Sent or paid invoices must be cancelled, not deleted.")
    await db.delete(inv)
    await record_audit(
        db, organization_id=ctx.org_id, action="finance.invoice.delete",
        actor_user_id=ctx.user_id, entity="invoice", entity_id=invoice_id,
        detail={"number": inv.number},
    )
    await db.commit()
    return {"deleted": True}


# ------------------------------------------------------------------ quotations
@router.get("/quotations")
async def list_quotations(
    ctx: Annotated[CurrentUser, Depends(require_permission("finance.view"))],
    db: DbSession,
    status: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[dict]:
    q = select(Quotation).where(Quotation.organization_id == ctx.org_id)
    if status:
        q = q.where(Quotation.status == status)
    rows = (await db.scalars(q.order_by(Quotation.created_at.desc()).limit(limit))).all()
    return [
        {
            "id": x.id, "number": x.number, "customer_name": x.customer_name,
            "issue_date": x.issue_date.isoformat(),
            "valid_until": x.valid_until.isoformat() if x.valid_until else None,
            "status": x.status, "items": x.items,
            "subtotal": float(x.subtotal), "tax_rate": float(x.tax_rate),
            "tax_amount": float(x.tax_amount), "total": float(x.total),
            "currency": x.currency, "notes": x.notes,
            "created_at": x.created_at.isoformat() if x.created_at else None,
        }
        for x in rows
    ]


@router.post("/quotations", status_code=201)
async def create_quotation(
    body: QuotationIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("finance.invoice.manage"))],
    db: DbSession,
) -> dict:
    subtotal, tax_amount, total = _compute(body.items, body.tax_rate)
    number = await _next_number(db, ctx.org_id, "QUO", Quotation)
    q = Quotation(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, number=number,
        customer_name=body.customer_name, customer_id=body.customer_id,
        issue_date=body.issue_date, valid_until=body.valid_until, status="draft",
        items=[i.model_dump() for i in body.items],
        subtotal=subtotal, tax_rate=body.tax_rate, tax_amount=tax_amount,
        total=total, currency=body.currency.upper(), notes=body.notes,
        created_by=ctx.user_id, created_at=datetime.now(timezone.utc),
    )
    db.add(q)
    await record_audit(
        db, organization_id=ctx.org_id, action="finance.quotation.create",
        actor_user_id=ctx.user_id, entity="quotation", entity_id=q.id,
        detail={"number": number, "total": total},
    )
    await db.commit()
    return {"id": q.id, "number": number, "total": total, "created": True}


class QuotationStatusIn(BaseModel):
    status: Literal["draft", "sent", "accepted", "rejected", "expired"]


@router.patch("/quotations/{quotation_id}")
async def update_quotation(
    quotation_id: str,
    body: QuotationStatusIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("finance.invoice.manage"))],
    db: DbSession,
) -> dict:
    q = await db.scalar(
        select(Quotation).where(
            Quotation.id == quotation_id, Quotation.organization_id == ctx.org_id
        )
    )
    if not q:
        raise NotFound("Quotation")
    q.status = body.status
    await db.commit()
    return {"updated": True, "status": q.status}


# ------------------------------------------------------------------ reporting
@router.get("/summary")
async def financial_summary(
    ctx: Annotated[CurrentUser, Depends(require_permission("finance.view"))],
    db: DbSession,
) -> dict:
    """Real aggregate over this organization's invoices — no fabricated numbers."""
    inv = Invoice.__table__
    rows = (
        await db.execute(
            select(Invoice.status, func.count(Invoice.id), func.coalesce(func.sum(Invoice.total), 0))
            .where(Invoice.organization_id == ctx.org_id)
            .group_by(Invoice.status)
        )
    ).all()
    by_status = {s: {"count": c, "total": float(t)} for s, c, t in rows}
    paid = by_status.get("paid", {"count": 0, "total": 0.0})
    outstanding = sum(
        v["total"] for k, v in by_status.items() if k in ("sent", "overdue")
    )
    quoted = await db.scalar(
        select(func.coalesce(func.sum(Quotation.total), 0)).where(
            Quotation.organization_id == ctx.org_id
        )
    )
    return {
        "currency_note": "Totals are summed per invoice; mixed currencies are not converted.",
        "invoices_by_status": by_status,
        "collected_total": paid["total"],
        "outstanding_total": round(outstanding, 2),
        "quotations_total": float(quoted or 0),
    }
