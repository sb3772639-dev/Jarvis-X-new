"""Dropshipping models — honest margins, no invented sales.

Safety rules encoded (spec §10):
- every cost field is user/provider supplied; margin is COMPUTED, never
  estimated silently — `margin_source` says where inputs came from.
- orders can only reach `fulfilled` with explicit fulfillment confirmation
  (API enforces `fulfillment_confirmed`), refunds need approval.
- shopify_* fields store IDs only; secrets live in backend/.env.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class DropProduct(Base):
    """A researched/selected product with transparent margin math."""

    __tablename__ = "drop_products"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    title: Mapped[str] = mapped_column(String(400))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source: Mapped[str] = mapped_column(String(60), default="manual")
    source_url: Mapped[str | None] = mapped_column(String(600), nullable=True)
    # cost side (all USD; every input stored, nothing assumed)
    unit_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    shipping_usd: Mapped[float] = mapped_column(Float, default=0.0)
    platform_fee_pct: Mapped[float] = mapped_column(Float, default=0.0)
    ads_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    selling_price_usd: Mapped[float] = mapped_column(Float, default=0.0)
    # computed at save time by modules.dropship.margin_snapshot
    profit_usd: Mapped[float] = mapped_column(Float, default=0.0)
    margin_pct: Mapped[float] = mapped_column(Float, default=0.0)
    margin_source: Mapped[str] = mapped_column(
        String(30), default="computed")   # computed | user_claimed
    # research metadata — honest labels, never fake demand numbers
    research: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    shopify_product_id: Mapped[str | None] = mapped_column(
        String(40), nullable=True)
    # link to inventory Product (same org) — dropship <-> stock visibility
    inventory_product_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="researching")
    # researching | selected | listed | rejected
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
        onupdate=func.now())


class DropSupplier(Base):
    """Supplier record — verification is manual and honest
    (`not_verified` until a human confirms)."""

    __tablename__ = "drop_suppliers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(255))
    website: Mapped[str | None] = mapped_column(String(600), nullable=True)
    country: Mapped[str | None] = mapped_column(String(80), nullable=True)
    contact_email: Mapped[str | None] = mapped_column(String(320),
                                                      nullable=True)
    # not_verified | verified_manually — never auto-claimed as "verified"
    verification: Mapped[str] = mapped_column(String(30),
                                              default="not_verified")
    verification_note: Mapped[str | None] = mapped_column(Text,
                                                          nullable=True)
    lead_time_days: Mapped[int | None] = mapped_column(Integer,
                                                       nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now())


class DropOrder(Base):
    """Manual dropshipping order — fulfillment confirmation is mandatory
    before status can become `fulfilled`; refunds require approval."""

    __tablename__ = "drop_orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    order_number: Mapped[str] = mapped_column(String(40), index=True)
    product_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    product_title: Mapped[str] = mapped_column(String(400))
    customer_name: Mapped[str | None] = mapped_column(String(255),
                                                      nullable=True)
    customer_email: Mapped[str | None] = mapped_column(String(320),
                                                       nullable=True)
    qty: Mapped[int] = mapped_column(Integer, default=1)
    # money — all recorded, none invented
    unit_cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    selling_price_usd: Mapped[float] = mapped_column(Float, default=0.0)
    shipping_paid_usd: Mapped[float] = mapped_column(Float, default=0.0)
    # pending | ordered_from_supplier | shipped | fulfilled | cancelled
    # | refund_requested | refunded
    status: Mapped[str] = mapped_column(String(30), default="pending",
                                        index=True)
    fulfillment_confirmed: Mapped[bool] = mapped_column(Boolean,
                                                        default=False)
    tracking_number: Mapped[str | None] = mapped_column(String(120),
                                                        nullable=True)
    supplier_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    shopify_order_id: Mapped[str | None] = mapped_column(String(40),
                                                         nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
        onupdate=func.now())


class DropResearchQuery(Base):
    """Saved research runs — stores what was asked + honest result summary."""

    __tablename__ = "drop_research_queries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    query: Mapped[str] = mapped_column(String(300))
    provider: Mapped[str] = mapped_column(String(60), default="none")
    # provider: dummyjson_demo | none (honest — no fake "market data")
    result_count: Mapped[int] = mapped_column(Integer, default=0)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    results: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    # opt-in automation: scheduler re-runs this query at most once/24h
    # (always labeled demo — never presented as fresh market data)
    auto_refresh: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True)
