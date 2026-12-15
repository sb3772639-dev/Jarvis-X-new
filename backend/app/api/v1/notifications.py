"""Notifications API — list, unread count, mark read (self only)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select

from app.core.deps import CurrentUser, DbSession, require_permission
from app.models.notifications import Notification
from app.modules.notifications import mark_read, unread_count

router = APIRouter(prefix="/notifications", tags=["notifications"])

Dep = Annotated[CurrentUser, Depends(require_permission("task.view"))]


class ReadIn(BaseModel):
    id: str | None = None
    all: bool = False


@router.get("")
async def list_notifications(
    ctx: Dep, db: DbSession,
    unread_only: bool = Query(False),
    limit: int = Query(50, ge=1, le=200),
) -> dict:
    """Visible rows = broadcast + addressed to the caller."""
    stmt = select(Notification).where(
        Notification.organization_id == ctx.org_id,
        (Notification.user_id.is_(None)) |
        (Notification.user_id == ctx.user_id))
    if unread_only:
        stmt = stmt.where(Notification.read_at.is_(None))
    rows = (await db.execute(
        stmt.order_by(Notification.created_at.desc()).limit(limit)
    )).scalars().all()
    return {
        "unread": await unread_count(db, ctx.org_id, ctx.user_id),
        "items": [{
            "id": n.id, "kind": n.kind, "title": n.title, "body": n.body,
            "link": n.link, "read": n.read_at is not None,
            "created_at": (n.created_at.isoformat()
                           if n.created_at else None),
        } for n in rows],
    }


@router.get("/unread-count")
async def count(ctx: Dep, db: DbSession) -> dict:
    return {"unread": await unread_count(db, ctx.org_id, ctx.user_id)}


@router.post("/read")
async def read(ctx: Dep, db: DbSession, body: ReadIn) -> dict:
    """Mark own notifications read — never touches other users' rows."""
    if not body.id and not body.all:
        return {"updated": 0}
    updated = await mark_read(db, ctx.org_id, ctx.user_id,
                              notification_id=body.id, all_=body.all)
    return {"updated": updated}
