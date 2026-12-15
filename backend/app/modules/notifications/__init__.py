"""In-app notifications — fire-and-forget helper + read-state queries.

`notify()` never raises into the caller's transaction path: a failed
notification insert is logged and dropped (the real action must not
fail because a bell badge could not be written).
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notifications import Notification

logger = logging.getLogger(__name__)


async def notify(db: AsyncSession, *, organization_id: str, title: str,
                 body: str | None = None, kind: str = "info",
                 user_id: str | None = None,
                 link: str | None = None) -> Notification | None:
    """Queue an in-app notification (caller's commit finalizes it)."""
    try:
        row = Notification(
            id=str(uuid.uuid4()), organization_id=organization_id,
            user_id=user_id, kind=kind, title=title[:300],
            body=body, link=link)
        db.add(row)
        await db.flush()
        # Live push (spec §17): every notification ALSO goes over the
        # org's WebSocket — fire-and-forget, never breaks the action.
        from app.core.ws import ws_broadcast

        await ws_broadcast(
            organization_id, "notification",
            id=row.id, title=row.title, kind=kind, link=link,
        )
        return row
    except Exception:  # noqa: BLE001 — never break the main action
        logger.exception("notification insert failed")
        await db.rollback()
        return None


async def unread_count(db: AsyncSession, organization_id: str,
                       user_id: str) -> int:
    """Unread = broadcast rows + rows addressed to this user."""
    stmt = select(func.count()).select_from(Notification).where(
        Notification.organization_id == organization_id,
        Notification.read_at.is_(None),
        (Notification.user_id.is_(None)) |
        (Notification.user_id == user_id))
    return int((await db.execute(stmt)).scalar_one())


async def mark_read(db: AsyncSession, organization_id: str, user_id: str,
                    notification_id: str | None = None,
                    all_: bool = False) -> int:
    """Mark one (or all visible) notifications read. Returns count."""
    stmt = select(Notification).where(
        Notification.organization_id == organization_id,
        Notification.read_at.is_(None),
        (Notification.user_id.is_(None)) |
        (Notification.user_id == user_id))
    if notification_id and not all_:
        stmt = stmt.where(Notification.id == notification_id)
    rows = (await db.execute(stmt)).scalars().all()
    now = datetime.now(timezone.utc)
    for row in rows:
        row.read_at = now
    await db.commit()
    return len(rows)
