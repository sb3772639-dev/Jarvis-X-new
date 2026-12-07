"""Billing models — plans, subscriptions, usage, licenses, support tickets."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

UUID = String(36)


class Plan(Base):
    __tablename__ = "plans"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    code: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    # free | starter | pro | business | enterprise
    name: Mapped[str] = mapped_column(String(100))
    price_monthly: Mapped[float] = mapped_column(Numeric(10, 2), default=0)
    price_yearly: Mapped[float] = mapped_column(Numeric(10, 2), default=0)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    trial_days: Mapped[int] = mapped_column(Integer, default=0)
    limits: Mapped[dict] = mapped_column(JSON, default=dict)
    # {"seats": 5, "ai_tokens_month": 100000, "workflows": 10,
    #  "storage_mb": 512, "agent_runs_month": 100}
    features: Mapped[list] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Subscription(Base):
    __tablename__ = "subscriptions"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, unique=True, index=True)
    plan_id: Mapped[str] = mapped_column(UUID, ForeignKey("plans.id"))
    status: Mapped[str] = mapped_column(String(20), default="trialing", index=True)
    # trialing | active | past_due | paused | cancelled
    provider: Mapped[str] = mapped_column(String(30), default="none")
    # none | stripe | jazzcash | easypaisa | manual
    provider_customer_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    provider_sub_ref: Mapped[str | None] = mapped_column(String(255), nullable=True)
    period_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UsageRecord(Base):
    __tablename__ = "usage_records"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    metric: Mapped[str] = mapped_column(String(50), index=True)
    # ai_tokens | agent_runs | api_calls | storage_mb | seats
    quantity: Mapped[int] = mapped_column(Integer, default=0)
    period: Mapped[str] = mapped_column(String(20), index=True)  # e.g. "2026-12"
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class License(Base):
    """Signed licenses for on-prem / desktop distribution."""

    __tablename__ = "licenses"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    license_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    product: Mapped[str] = mapped_column(String(50), default="jarvis-x-enterprise")
    edition: Mapped[str] = mapped_column(String(30), default="pro")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)  # seats, features, expiry
    signature: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    # active | revoked | expired
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SupportTicket(Base):
    __tablename__ = "support_tickets"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    subject: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(50), default="general")
    # general | billing | bug | feature | security
    priority: Mapped[str] = mapped_column(String(10), default="normal")
    # low | normal | high | urgent
    status: Mapped[str] = mapped_column(String(20), default="open", index=True)
    # open | in_progress | answered | closed
    created_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class TicketReply(Base):
    __tablename__ = "ticket_replies"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    ticket_id: Mapped[str] = mapped_column(
        UUID, ForeignKey("support_tickets.id"), index=True
    )
    author_user_id: Mapped[str | None] = mapped_column(UUID, nullable=True)
    author_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    is_staff: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
