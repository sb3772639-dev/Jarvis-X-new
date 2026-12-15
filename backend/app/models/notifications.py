"""Notification model — in-app inbox (bell + page), per-org, per-user.

Read state lives on the row (read_at). Nothing here is ever sent
externally; email goes through the existing outbox/approval path.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    # null = broadcast to whole org (everyone sees it)
    user_id: Mapped[str | None] = mapped_column(String(36), nullable=True,
                                                index=True)
    # info | task | approval | trading | social | security | error
    kind: Mapped[str] = mapped_column(String(30), default="info")
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    # optional dashboard path, e.g. /dashboard/approvals
    link: Mapped[str | None] = mapped_column(String(300), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True)
