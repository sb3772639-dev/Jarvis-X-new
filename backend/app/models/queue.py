"""Durable job queue — restart-safe pending work with retries.

Rows live in the database, so a crash/restart never loses enqueued work:
the scheduler recovers stale locks and drains due jobs on its next tick.
Honest statuses only: pending | running | done | dead (dead = retries
exhausted, `last_error` kept — never silently dropped).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

UUID = String(36)


class JobQueue(Base):
    __tablename__ = "job_queue"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str | None] = mapped_column(UUID, nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(50), index=True)
    # e.g. "workflow.run" — dispatch key for the handler registry
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    # Dedupe is code-level against ACTIVE rows only (pending/running), so a
    # completed key can be enqueued again for a later run.
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # pending | running | done | dead
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    run_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
