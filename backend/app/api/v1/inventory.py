"""Inventory API — products, stock movements (org-scoped)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.models.inventory import Product, StockMovement

router = APIRouter(prefix="/inventory", tags=["inventory"])


class ProductIn(BaseModel):
    sku: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    unit_price: float = Field(default=0, ge=0)
    currency: str = Field(default="USD", max_length=3)
    quantity: int = Field(default=0, ge=0)
    reorder_level: int = Field(default=0, ge=0)


class ProductUpdateIn(BaseModel):
    name: str | None = None
    description: str | None = None
    unit_price: float | None = Field(default=None, ge=0)
    reorder_level: int | None = Field(default=None, ge=0)


class MovementIn(BaseModel):
    product_id: str
    delta: int
    reason: Literal["manual", "sale", "purchase", "adjustment", "return"] = "manual"
    reference: str | None = None


def _prod_dict(p: Product) -> dict:
    return {
        "id": p.id, "sku": p.sku, "name": p.name, "description": p.description,
        "unit_price": float(p.unit_price), "currency": p.currency,
        "quantity": p.quantity, "reorder_level": p.reorder_level,
        "low_stock": p.quantity <= p.reorder_level,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


@router.get("/products")
async def list_products(
    ctx: Annotated[CurrentUser, Depends(require_permission("inventory.view"))],
    db: DbSession,
    q: str | None = None,
    low_stock: bool = False,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    query = select(Product).where(Product.organization_id == ctx.org_id)
    if q:
        like = f"%{q}%"
        query = query.where((Product.name.ilike(like)) | (Product.sku.ilike(like)))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (
        await db.scalars(query.order_by(Product.name).limit(limit).offset(offset))
    ).all()
    items = [_prod_dict(p) for p in rows]
    if low_stock:
        items = [p for p in items if p["low_stock"]]
    return {"total": total or 0, "items": items}


@router.post("/products", status_code=201)
async def create_product(
    body: ProductIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("inventory.manage"))],
    db: DbSession,
) -> dict:
    dup = await db.scalar(
        select(Product).where(
            Product.organization_id == ctx.org_id, Product.sku == body.sku
        )
    )
    if dup:
        from app.core.errors import Conflict

        raise Conflict("SKU already exists in this organization.")
    p = Product(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        sku=body.sku, name=body.name, description=body.description,
        unit_price=body.unit_price, currency=body.currency.upper(),
        quantity=body.quantity, reorder_level=body.reorder_level,
        created_at=datetime.now(timezone.utc),
    )
    db.add(p)
    if body.quantity:
        db.add(StockMovement(
            id=str(uuid.uuid4()), organization_id=ctx.org_id, product_id=p.id,
            delta=body.quantity, reason="adjustment",
            reference="initial stock", actor_user_id=ctx.user_id,
            created_at=datetime.now(timezone.utc),
        ))
    await record_audit(
        db, organization_id=ctx.org_id, action="inventory.product.create",
        actor_user_id=ctx.user_id, entity="product", entity_id=p.id,
        detail={"sku": p.sku, "name": p.name},
    )
    await db.commit()
    return {"id": p.id, "created": True, "product": _prod_dict(p)}


@router.patch("/products/{product_id}")
async def update_product(
    product_id: str,
    body: ProductUpdateIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("inventory.manage"))],
    db: DbSession,
) -> dict:
    p = await db.scalar(
        select(Product).where(Product.id == product_id, Product.organization_id == ctx.org_id)
    )
    if not p:
        raise NotFound("Product")
    data = body.model_dump(exclude_none=True)
    for k, v in data.items():
        setattr(p, k, v)
    await db.commit()
    return {"updated": True, "product": _prod_dict(p)}


@router.post("/movements", status_code=201)
async def record_movement(
    body: MovementIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("inventory.manage"))],
    db: DbSession,
) -> dict:
    p = await db.scalar(
        select(Product).where(Product.id == body.product_id, Product.organization_id == ctx.org_id)
    )
    if not p:
        raise NotFound("Product")
    new_qty = p.quantity + body.delta
    if new_qty < 0:
        raise ValidationFailed(
            f"Insufficient stock: current={p.quantity}, requested change={body.delta}."
        )
    p.quantity = new_qty
    m = StockMovement(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, product_id=p.id,
        delta=body.delta, reason=body.reason, reference=body.reference,
        actor_user_id=ctx.user_id, created_at=datetime.now(timezone.utc),
    )
    db.add(m)
    await record_audit(
        db, organization_id=ctx.org_id, action="inventory.movement",
        actor_user_id=ctx.user_id, entity="product", entity_id=p.id,
        detail={"delta": body.delta, "reason": body.reason, "new_qty": new_qty},
    )
    await db.commit()
    return {"movement_id": m.id, "quantity": p.quantity}


@router.get("/movements")
async def list_movements(
    ctx: Annotated[CurrentUser, Depends(require_permission("inventory.view"))],
    db: DbSession,
    product_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=300),
) -> list[dict]:
    q = select(StockMovement).where(StockMovement.organization_id == ctx.org_id)
    if product_id:
        q = q.where(StockMovement.product_id == product_id)
    rows = (await db.scalars(q.order_by(StockMovement.created_at.desc()).limit(limit))).all()
    return [
        {
            "id": m.id, "product_id": m.product_id, "delta": m.delta,
            "reason": m.reason, "reference": m.reference,
            "created_at": m.created_at.isoformat() if m.created_at else None,
        }
        for m in rows
    ]


@router.delete("/products/{product_id}")
async def delete_product(
    product_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("inventory.manage"))],
    db: DbSession,
) -> dict:
    p = await db.scalar(
        select(Product).where(Product.id == product_id, Product.organization_id == ctx.org_id)
    )
    if not p:
        raise NotFound("Product")
    await db.delete(p)
    await record_audit(
        db, organization_id=ctx.org_id, action="inventory.product.delete",
        actor_user_id=ctx.user_id, entity="product", entity_id=product_id,
        detail={"sku": p.sku},
    )
    await db.commit()
    return {"deleted": True}
