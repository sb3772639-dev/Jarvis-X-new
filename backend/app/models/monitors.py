"""Proactive monitors (spec §14) — website uptime checks + daily summary log.

Three new tables (auto-created by `create_all`, no column patches needed
on existing tables):
- site_monitors        : one row per watched URL (org-scoped).
- site_monitor_checks  : probe history (pruned to CHECK_RETENTION_DAYS).
- daily_summary_logs   : (org, day) — at most ONE summary per org per day.
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

UUID = String(36)


class SiteMonitor(Base):
    __tablename__ = "site_monitors"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(
        UUID, ForeignKey("organizations.id"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(2048))
    interval_minutes: Mapped[int] = mapped_column(Integer, default=5)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_status: Mapped[str | None] = mapped_column(String(10), nullable=True)
    # up | down | error (error = URL/probe rejected before any request)
    last_http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    last_notified_status: Mapped[str | None] = mapped_column(
        String(10), nullable=True
    )  # baseline so notifications fire only on STATE CHANGE
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class SiteMonitorCheck(Base):
    __tablename__ = "site_monitor_checks"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    monitor_id: Mapped[str] = mapped_column(
        UUID, ForeignKey("site_monitors.id"), index=True
    )
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    status: Mapped[str] = mapped_column(String(10))
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)


class DailySummaryLog(Base):
    """Composite PK guarantees at most one daily summary per org per day."""

    __tablename__ = "daily_summary_logs"

    organization_id: Mapped[str] = mapped_column(UUID, primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
