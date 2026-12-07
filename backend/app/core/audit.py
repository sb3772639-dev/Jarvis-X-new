"""Audit logging — who did what, when, from where.

Every sensitive action writes an immutable audit row. The Security Center
reads this table; rows are never updated or deleted by application code.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.dialects.sqlite import JSON as SQLiteJSON
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

logger = logging.getLogger(__name__)

# Use JSON that works on both SQLite and PostgreSQL
try:
    from sqlalchemy import JSON
except ImportError:  # pragma: no cover
    JSON = SQLiteJSON


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("organizations.id"), index=True
    )
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    actor_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    action: Mapped[str] = mapped_column(String(100), index=True)   # e.g. "member.role.change"
    entity: Mapped[str | None] = mapped_column(String(100), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


async def record_audit(
    db: AsyncSession,
    *,
    organization_id: str,
    action: str,
    actor_user_id: str | None = None,
    actor_label: str | None = None,
    entity: str | None = None,
    entity_id: str | None = None,
    detail: dict[str, Any] | str | None = None,
    ip: str | None = None,
    commit: bool = False,
) -> AuditLog:
    import json
    import uuid

    if isinstance(detail, (dict, list)):
        detail_str = json.dumps(detail, default=str)
    else:
        detail_str = detail

    row = AuditLog(
        id=str(uuid.uuid4()),
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        actor_label=actor_label,
        action=action,
        entity=entity,
        entity_id=entity_id,
        detail=detail_str,
        ip=ip,
        created_at=datetime.now(timezone.utc),
    )
    db.add(row)
    if commit:
        await db.commit()
    else:
        await db.flush()
    logger.info(
        "AUDIT org=%s actor=%s action=%s entity=%s.%s",
        organization_id, actor_user_id or actor_label, action, entity, entity_id,
    )
    return row
