"""Dropshipping API — research, margins, suppliers, orders, Shopify.

Honesty rules (spec §10):
- research results are labeled demo (DummyJSON) — never sold as demand.
- margins computed from explicit inputs only.
- orders: `fulfilled` REQUIRES fulfillment_confirmed=true; refunds only
  via status change that the API records in audit (no silent money moves).
- Shopify endpoints report not_configured until backend/.env keys exist.
"""
from __future__ import annotations

import logging
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.models.dropship import (
    DropOrder,
    DropProduct,
    DropResearchQuery,
    DropSupplier,
)
from app.modules import shopify
from app.modules.dropship import margin_snapshot, research_products
from app.modules.dropship.csv_import import (
    parse_products_csv,
    parse_suppliers_csv,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/dropship", tags=["dropshipping"])

ViewDep = Annotated[CurrentUser, Depends(require_permission("dropship.view"))]
ManageDep = Annotated[
    CurrentUser, Depends(require_permission("dropship.manage"))]


def _id() -> str:
    return str(uuid.uuid4())


# ------------------------------------------------------------------ input

class ResearchIn(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    limit: int = Field(default=8, ge=1, le=20)


class MarginIn(BaseModel):
    unit_cost_usd: float = Field(default=0, ge=0)
    shipping_usd: float = Field(default=0, ge=0)
    selling_price_usd: float = Field(default=0, ge=0)
    platform_fee_pct: float = Field(default=0, ge=0, le=100)
    ads_cost_usd: float = Field(default=0, ge=0)


class ProductIn(MarginIn):
    title: str = Field(min_length=1, max_length=400)
    description: str | None = Field(default=None, max_length=10_000)
    category: str | None = Field(default=None, max_length=120)
    source: str = Field(default="manual", max_length=60)
    source_url: str | None = Field(default=None, max_length=600)


class ProductPatchIn(BaseModel):
    """Partial product edit — only provided fields change; margin is
    recomputed whenever any cost/price input is present (computed, never
    guessed)."""

    title: str | None = Field(default=None, min_length=1, max_length=400)
    description: str | None = Field(default=None, max_length=10_000)
    category: str | None = Field(default=None, max_length=120)
    source: str | None = Field(default=None, max_length=60)
    source_url: str | None = Field(default=None, max_length=600)
    status: str | None = Field(
        default=None,
        pattern="^(researching|selected|listed|rejected)$")
    unit_cost_usd: float | None = Field(default=None, ge=0)
    shipping_usd: float | None = Field(default=None, ge=0)
    platform_fee_pct: float | None = Field(default=None, ge=0, le=100)
    ads_cost_usd: float | None = Field(default=None, ge=0)
    selling_price_usd: float | None = Field(default=None, ge=0)


class CsvImportIn(BaseModel):
    """CSV text (header row required) — parse errors come back per line
    instead of silently dropping or zero-filling bad rows."""

    csv: str = Field(min_length=1, max_length=1_000_000)
    dry_run: bool = False


class LinkInventoryIn(BaseModel):
    inventory_product_id: str = Field(min_length=1, max_length=36)


class ResearchPatchIn(BaseModel):
    auto_refresh: bool


class SupplierIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    website: str | None = Field(default=None, max_length=600)
    country: str | None = Field(default=None, max_length=80)
    contact_email: str | None = Field(default=None, max_length=320)
    lead_time_days: int | None = Field(default=None, ge=0, le=365)
    notes: str | None = Field(default=None, max_length=5000)


class SupplierVerifyIn(BaseModel):
    verification: str = Field(pattern="^(not_verified|verified_manually)$")
    verification_note: str | None = Field(default=None, max_length=2000)


class OrderIn(BaseModel):
    order_number: str = Field(min_length=1, max_length=40)
    product_title: str = Field(min_length=1, max_length=400)
    product_id: str | None = None
    customer_name: str | None = Field(default=None, max_length=255)
    customer_email: str | None = Field(default=None, max_length=320)
    qty: int = Field(default=1, ge=1, le=1000)
    unit_cost_usd: float = Field(default=0, ge=0)
    selling_price_usd: float = Field(default=0, ge=0)
    supplier_id: str | None = None
    notes: str | None = Field(default=None, max_length=5000)


class OrderStatusIn(BaseModel):
    status: str = Field(pattern="^(pending|ordered_from_supplier|shipped|"
                                "fulfilled|cancelled|refund_requested|"
                                "refunded)$")
    fulfillment_confirmed: bool = False
    tracking_number: str | None = Field(default=None, max_length=120)
    notes: str | None = Field(default=None, max_length=5000)


class ShopifyProductUpdateIn(BaseModel):
    title: str | None = Field(default=None, max_length=400)
    description: str | None = Field(default=None, max_length=10_000)
    price: float | None = Field(default=None, gt=0)


# --------------------------------------------------------------- helpers

def _product_dict(p: DropProduct) -> dict:
    return {
        "id": p.id, "title": p.title, "description": p.description,
        "category": p.category, "source": p.source,
        "source_url": p.source_url, "unit_cost_usd": p.unit_cost_usd,
        "shipping_usd": p.shipping_usd,
        "platform_fee_pct": p.platform_fee_pct,
        "ads_cost_usd": p.ads_cost_usd,
        "selling_price_usd": p.selling_price_usd,
        "profit_usd": p.profit_usd, "margin_pct": p.margin_pct,
        "margin_source": p.margin_source, "research": p.research,
        "shopify_product_id": p.shopify_product_id,
        "inventory_product_id": p.inventory_product_id,
        "status": p.status,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


def _order_dict(o: DropOrder) -> dict:
    return {
        "id": o.id, "order_number": o.order_number,
        "product_id": o.product_id, "product_title": o.product_title,
        "customer_name": o.customer_name, "customer_email": o.customer_email,
        "qty": o.qty, "unit_cost_usd": o.unit_cost_usd,
        "selling_price_usd": o.selling_price_usd,
        "shipping_paid_usd": o.shipping_paid_usd, "status": o.status,
        "fulfillment_confirmed": o.fulfillment_confirmed,
        "tracking_number": o.tracking_number,
        "supplier_id": o.supplier_id, "shopify_order_id": o.shopify_order_id,
        "notes": o.notes,
        "created_at": o.created_at.isoformat() if o.created_at else None,
    }


def _supplier_dict(s: DropSupplier) -> dict:
    return {
        "id": s.id, "name": s.name, "website": s.website,
        "country": s.country, "contact_email": s.contact_email,
        "verification": s.verification,
        "verification_note": s.verification_note,
        "lead_time_days": s.lead_time_days, "notes": s.notes,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


# --------------------------------------------------------------- status

@router.get("/status")
async def status(ctx: ViewDep) -> dict:
    """Department honesty snapshot: research provider + Shopify keys."""
    return {
        "research_provider": "dummyjson_demo (free, no key, DEMO catalog)",
        "shopify": shopify.status(),
        "budget_note": ("Zero-cost by default: demo research + manual "
                        "supplier tracking. Paid market-data APIs are "
                        "never required."),
    }


# -------------------------------------------------------------- research

@router.post("/research")
async def research(ctx: ManageDep, db: DbSession,
                   body: ResearchIn) -> dict:
    """Run honest product research (demo-labeled) and remember the run."""
    result = await research_products(body.query, body.limit)
    row = DropResearchQuery(
        id=_id(), organization_id=ctx.org_id, query=body.query,
        provider=result.get("provider", "none"),
        result_count=len(result.get("results", [])),
        note=result.get("note"), results=result.get("results"),
    )
    db.add(row)
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.research.run",
                       actor_user_id=ctx.user_id,
                       entity="drop_research", entity_id=row.id,
                       detail={"query": body.query,
                               "provider": row.provider,
                               "count": row.result_count}, commit=True)
    return result


@router.get("/research")
async def research_history(ctx: ViewDep, db: DbSession,
                           limit: int = Query(20, ge=1, le=100)) -> list[dict]:
    rows = (await db.execute(select(DropResearchQuery).where(
        DropResearchQuery.organization_id == ctx.org_id).order_by(
        DropResearchQuery.created_at.desc()).limit(limit))).scalars().all()
    return [{
        "id": r.id, "query": r.query, "provider": r.provider,
        "result_count": r.result_count, "note": r.note,
        "auto_refresh": bool(r.auto_refresh),
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in rows]


@router.patch("/research/{research_id}")
async def update_research(ctx: ManageDep, db: DbSession,
                          research_id: str,
                          body: ResearchPatchIn) -> dict:
    """Opt in/out of scheduled re-search (max once/24h, always re-labeled
    demo — automation never upgrades demo data into market data)."""
    r = await db.scalar(select(DropResearchQuery).where(
        DropResearchQuery.id == research_id,
        DropResearchQuery.organization_id == ctx.org_id))
    if not r:
        raise NotFound("Research query")
    r.auto_refresh = body.auto_refresh
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.research.auto_refresh_toggle",
                       actor_user_id=ctx.user_id, entity="drop_research",
                       entity_id=r.id,
                       detail={"auto_refresh": r.auto_refresh},
                       commit=True)
    return {"id": r.id, "query": r.query,
            "auto_refresh": r.auto_refresh}


@router.post("/margin")
async def margin(ctx: ViewDep, body: MarginIn) -> dict:
    """Pure margin calculator — computed from inputs, never guessed."""
    return margin_snapshot(body.unit_cost_usd, body.shipping_usd,
                           body.selling_price_usd, body.platform_fee_pct,
                           body.ads_cost_usd)


# -------------------------------------------------------------- products

@router.get("/products")
async def list_products(ctx: ViewDep, db: DbSession) -> list[dict]:
    rows = (await db.execute(select(DropProduct).where(
        DropProduct.organization_id == ctx.org_id).order_by(
        DropProduct.created_at.desc()))).scalars().all()
    return [_product_dict(p) for p in rows]


@router.post("/products", status_code=201)
async def create_product(ctx: ManageDep, db: DbSession,
                         body: ProductIn) -> dict:
    m = margin_snapshot(body.unit_cost_usd, body.shipping_usd,
                        body.selling_price_usd, body.platform_fee_pct,
                        body.ads_cost_usd)
    p = DropProduct(
        id=_id(), organization_id=ctx.org_id, title=body.title,
        description=body.description, category=body.category,
        source=body.source, source_url=body.source_url,
        unit_cost_usd=body.unit_cost_usd, shipping_usd=body.shipping_usd,
        platform_fee_pct=body.platform_fee_pct,
        ads_cost_usd=body.ads_cost_usd,
        selling_price_usd=body.selling_price_usd,
        profit_usd=m["profit_usd"], margin_pct=m["margin_pct"],
        margin_source="computed", status="selected",
        created_by=ctx.user_id,
    )
    db.add(p)
    await db.commit()
    await db.refresh(p)
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.product.create",
                       actor_user_id=ctx.user_id, entity="drop_product",
                       entity_id=p.id,
                       detail={"margin_pct": p.margin_pct,
                               "profit": p.profit_usd}, commit=True)
    return _product_dict(p)


@router.delete("/products/{product_id}")
async def delete_product(ctx: ManageDep, db: DbSession,
                         product_id: str) -> dict:
    p = await db.scalar(select(DropProduct).where(
        DropProduct.id == product_id,
        DropProduct.organization_id == ctx.org_id))
    if not p:
        raise NotFound("Product")
    await db.delete(p)
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.product.delete",
                       actor_user_id=ctx.user_id, entity="drop_product",
                       entity_id=product_id, commit=True)
    return {"deleted": True}


@router.patch("/products/{product_id}")
async def update_product(ctx: ManageDep, db: DbSession, product_id: str,
                         body: ProductPatchIn) -> dict:
    """Edit a product; margin recomputed from the FULL cost picture
    (updated fields merged over stored values — never from the patch
    alone, which would zero the untouched inputs)."""
    p = await db.scalar(select(DropProduct).where(
        DropProduct.id == product_id,
        DropProduct.organization_id == ctx.org_id))
    if not p:
        raise NotFound("Product")
    data = body.model_dump(exclude_unset=True)
    if not data:
        raise ValidationFailed("Nothing to update.")
    # explicit null is only meaningful for nullable columns; null on a
    # required column would blow up as a 500 IntegrityError — reject it
    nullable_ok = {"description", "category", "source_url"}
    nulls = [k for k, v in data.items()
             if v is None and k not in nullable_ok]
    if nulls:
        raise ValidationFailed(
            f"Field(s) cannot be null: {', '.join(sorted(nulls))}. "
            "Send an empty string to clear text fields instead.")

    cost_keys = {"unit_cost_usd", "shipping_usd", "platform_fee_pct",
                 "ads_cost_usd", "selling_price_usd"}
    if cost_keys & data.keys():
        m = margin_snapshot(
            data.get("unit_cost_usd", p.unit_cost_usd),
            data.get("shipping_usd", p.shipping_usd),
            data.get("selling_price_usd", p.selling_price_usd),
            data.get("platform_fee_pct", p.platform_fee_pct),
            data.get("ads_cost_usd", p.ads_cost_usd),
        )
        p.profit_usd = m["profit_usd"]
        p.margin_pct = m["margin_pct"]
        p.margin_source = "computed"

    for key, value in data.items():
        setattr(p, key, value)
    await db.commit()
    await db.refresh(p)
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.product.update",
                       actor_user_id=ctx.user_id, entity="drop_product",
                       entity_id=p.id,
                       detail={"fields": sorted(data),
                               "margin_pct": p.margin_pct}, commit=True)
    return _product_dict(p)


@router.post("/products/import")
async def import_products(ctx: ManageDep, db: DbSession,
                          body: CsvImportIn) -> dict:
    """Bulk-create products from CSV. Bad rows come back with line
    numbers (never silently skipped, never zero-filled); duplicates of
    an existing title in this org are counted, not overwritten."""
    parsed = parse_products_csv(body.csv)
    if parsed["total"] == 0:  # structural problem (header/empty/size)
        raise ValidationFailed("; ".join(parsed["errors"][:5]))
    if body.dry_run:
        return {"dry_run": True, "valid_rows": len(parsed["rows"]),
                "created": 0, "duplicates": 0,
                "errors": parsed["errors"]}

    created = duplicates = 0
    for row in parsed["rows"]:
        dup = await db.scalar(select(DropProduct.id).where(
            DropProduct.organization_id == ctx.org_id,
            DropProduct.title == row["title"]))
        if dup:
            duplicates += 1
            continue
        m = margin_snapshot(
            float(row.get("unit_cost_usd", 0)),
            float(row.get("shipping_usd", 0)),
            float(row.get("selling_price_usd", 0)),
            float(row.get("platform_fee_pct", 0)),
            float(row.get("ads_cost_usd", 0)))
        db.add(DropProduct(
            id=_id(), organization_id=ctx.org_id, title=row["title"],
            description=row.get("description"),
            category=row.get("category"),
            source=row.get("source", "csv_import"),
            source_url=row.get("source_url"),
            unit_cost_usd=float(row.get("unit_cost_usd", 0)),
            shipping_usd=float(row.get("shipping_usd", 0)),
            platform_fee_pct=float(row.get("platform_fee_pct", 0)),
            ads_cost_usd=float(row.get("ads_cost_usd", 0)),
            selling_price_usd=float(row.get("selling_price_usd", 0)),
            profit_usd=m["profit_usd"], margin_pct=m["margin_pct"],
            margin_source="computed", status="selected",
            created_by=ctx.user_id,
        ))
        created += 1
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.product.import",
                       actor_user_id=ctx.user_id, entity="drop_product",
                       entity_id=None,
                       detail={"created": created,
                               "duplicates": duplicates,
                               "row_errors": len(parsed["errors"])},
                       commit=True)
    return {"dry_run": False, "created": created,
            "duplicates": duplicates, "errors": parsed["errors"]}


# ------------------------------------------------------- inventory link

@router.post("/products/{product_id}/link-inventory")
async def link_inventory(ctx: ManageDep, db: DbSession, product_id: str,
                         body: LinkInventoryIn) -> dict:
    """Attach this dropship product to an inventory Product (same org)
    so stock reality is visible next to the listing decision."""
    p = await db.scalar(select(DropProduct).where(
        DropProduct.id == product_id,
        DropProduct.organization_id == ctx.org_id))
    if not p:
        raise NotFound("Product")
    from app.models.inventory import Product as InventoryProduct

    inv = await db.scalar(select(InventoryProduct).where(
        InventoryProduct.id == body.inventory_product_id,
        InventoryProduct.organization_id == ctx.org_id))
    if not inv:
        raise NotFound("Inventory product")
    p.inventory_product_id = inv.id
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.product.link_inventory",
                       actor_user_id=ctx.user_id, entity="drop_product",
                       entity_id=p.id,
                       detail={"inventory_product_id": inv.id,
                               "sku": inv.sku}, commit=True)
    return _product_dict(p)


@router.delete("/products/{product_id}/link-inventory")
async def unlink_inventory(ctx: ManageDep, db: DbSession,
                           product_id: str) -> dict:
    p = await db.scalar(select(DropProduct).where(
        DropProduct.id == product_id,
        DropProduct.organization_id == ctx.org_id))
    if not p:
        raise NotFound("Product")
    old = p.inventory_product_id
    p.inventory_product_id = None
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.product.unlink_inventory",
                       actor_user_id=ctx.user_id, entity="drop_product",
                       entity_id=p.id,
                       detail={"was": old}, commit=True)
    return _product_dict(p)


# ------------------------------------------------------------- suppliers

@router.get("/suppliers")
async def list_suppliers(ctx: ViewDep, db: DbSession) -> list[dict]:
    rows = (await db.execute(select(DropSupplier).where(
        DropSupplier.organization_id == ctx.org_id).order_by(
        DropSupplier.created_at.desc()))).scalars().all()
    return [_supplier_dict(s) for s in rows]


@router.post("/suppliers", status_code=201)
async def create_supplier(ctx: ManageDep, db: DbSession,
                          body: SupplierIn) -> dict:
    s = DropSupplier(id=_id(), organization_id=ctx.org_id, **body.model_dump())
    db.add(s)
    await db.commit()
    await db.refresh(s)
    return _supplier_dict(s)


@router.post("/suppliers/import")
async def import_suppliers(ctx: ManageDep, db: DbSession,
                           body: CsvImportIn) -> dict:
    """Bulk-create suppliers from CSV. Verification stays
    `not_verified` — imports can never claim a verified supplier."""
    parsed = parse_suppliers_csv(body.csv)
    if parsed["total"] == 0:
        raise ValidationFailed("; ".join(parsed["errors"][:5]))
    if body.dry_run:
        return {"dry_run": True, "valid_rows": len(parsed["rows"]),
                "created": 0, "duplicates": 0, "errors": parsed["errors"]}

    created = duplicates = 0
    for row in parsed["rows"]:
        dup = await db.scalar(select(DropSupplier.id).where(
            DropSupplier.organization_id == ctx.org_id,
            DropSupplier.name == row["name"]))
        if dup:
            duplicates += 1
            continue
        db.add(DropSupplier(
            id=_id(), organization_id=ctx.org_id, name=row["name"],
            website=row.get("website"), country=row.get("country"),
            contact_email=row.get("contact_email"),
            lead_time_days=(int(row["lead_time_days"])
                            if "lead_time_days" in row else None),
            notes=row.get("notes"),
            verification="not_verified",
        ))
        created += 1
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.supplier.import",
                       actor_user_id=ctx.user_id, entity="drop_supplier",
                       entity_id=None,
                       detail={"created": created,
                               "duplicates": duplicates,
                               "row_errors": len(parsed["errors"])},
                       commit=True)
    return {"dry_run": False, "created": created,
            "duplicates": duplicates, "errors": parsed["errors"]}


@router.put("/suppliers/{supplier_id}/verify")
async def verify_supplier(ctx: ManageDep, db: DbSession, supplier_id: str,
                          body: SupplierVerifyIn) -> dict:
    """Manual verification only — the system never auto-claims verified."""
    s = await db.scalar(select(DropSupplier).where(
        DropSupplier.id == supplier_id,
        DropSupplier.organization_id == ctx.org_id))
    if not s:
        raise NotFound("Supplier")
    s.verification = body.verification
    s.verification_note = body.verification_note
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.supplier.verify",
                       actor_user_id=ctx.user_id, entity="drop_supplier",
                       entity_id=s.id,
                       detail={"verification": s.verification}, commit=True)
    return _supplier_dict(s)


# ---------------------------------------------------------------- orders

@router.get("/orders")
async def list_orders(ctx: ViewDep, db: DbSession) -> list[dict]:
    rows = (await db.execute(select(DropOrder).where(
        DropOrder.organization_id == ctx.org_id).order_by(
        DropOrder.created_at.desc()))).scalars().all()
    return [_order_dict(o) for o in rows]


@router.post("/orders", status_code=201)
async def create_order(ctx: ManageDep, db: DbSession,
                       body: OrderIn) -> dict:
    o = DropOrder(id=_id(), organization_id=ctx.org_id,
                  **body.model_dump())
    db.add(o)
    await db.commit()
    await db.refresh(o)
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.order.create",
                       actor_user_id=ctx.user_id, entity="drop_order",
                       entity_id=o.id, detail={"number": o.order_number},
                       commit=True)
    return _order_dict(o)


@router.patch("/orders/{order_id}")
async def update_order(ctx: ManageDep, db: DbSession, order_id: str,
                       body: OrderStatusIn) -> dict:
    """Status transitions with spec §10 guards:
    - `fulfilled` requires fulfillment_confirmed=true (no fake delivery)
    - `refunded` requires going through refund_requested first (money
      moves are never silent — audit records every change).
    """
    o = await db.scalar(select(DropOrder).where(
        DropOrder.id == order_id,
        DropOrder.organization_id == ctx.org_id))
    if not o:
        raise NotFound("Order")
    if body.status == "fulfilled" and not body.fulfillment_confirmed:
        raise ValidationFailed(
            "fulfillment_confirmed=true required — we never mark orders "
            "fulfilled without confirmed fulfillment.")
    if body.status == "refunded" and o.status != "refund_requested":
        raise ValidationFailed(
            "Refund must go through refund_requested first (approval "
            "visibility), then refunded.")
    old = o.status
    o.status = body.status
    if body.fulfillment_confirmed:
        o.fulfillment_confirmed = True
    if body.tracking_number:
        o.tracking_number = body.tracking_number
    if body.notes:
        o.notes = body.notes
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.order.status",
                       actor_user_id=ctx.user_id, entity="drop_order",
                       entity_id=o.id,
                       detail={"from": old, "to": o.status,
                               "fulfillment_confirmed":
                                   o.fulfillment_confirmed}, commit=True)
    return _order_dict(o)


# --------------------------------------------------------------- shopify

@router.get("/shopify/products")
async def shopify_products(ctx: ViewDep,
                           limit: int = Query(50, ge=1, le=250)) -> dict:
    return await shopify.list_products(limit)


@router.get("/shopify/orders")
async def shopify_orders(ctx: ViewDep,
                         limit: int = Query(50, ge=1, le=250)) -> dict:
    return await shopify.list_orders(limit)


@router.get("/shopify/inventory")
async def shopify_inventory(ctx: ViewDep) -> dict:
    return await shopify.inventory_levels()


@router.get("/shopify/sales-report")
async def shopify_sales(ctx: ViewDep,
                        days: int = Query(30, ge=1, le=365)) -> dict:
    """Real numbers only — computed from Shopify's own orders."""
    return await shopify.sales_report(days)


@router.patch("/shopify/products/{product_id}")
async def shopify_update_product(ctx: ManageDep, db: DbSession,
                                 product_id: str,
                                 body: ShopifyProductUpdateIn) -> dict:
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    if not payload:
        raise ValidationFailed("Nothing to update.")
    res = await shopify.update_product(product_id, payload)
    await record_audit(db, organization_id=ctx.org_id,
                       action="dropship.shopify.product_update",
                       actor_user_id=ctx.user_id,
                       entity="shopify_product", entity_id=product_id,
                       detail={"status": res.get("status"),
                               "fields": list(payload)}, commit=True)
    return res
