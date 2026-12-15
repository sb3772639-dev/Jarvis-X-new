"""Website uptime monitors API (spec §14) — list / create / delete /
check-now / history.

- GET endpoints: any signed-in user (org-scoped data only).
- Mutations: require `workflow.manage` (same bar as automations).
- Probes are read-only HTTP GETs; a bad scheme (file:// etc.) is
  rejected at the API boundary with an honest validation error.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Annotated
from urllib.parse import urlparse

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, CurrentUserDep, DbSession, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.models.monitors import SiteMonitor, SiteMonitorCheck
from app.modules import monitors as monitors_mod

router = APIRouter(prefix="/monitors", tags=["monitors"])

ViewDep = CurrentUserDep
ManageDep = Annotated[CurrentUser, Depends(require_permission("workflow.manage"))]


class MonitorIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=1, max_length=2048)
    interval_minutes: int = Field(default=5, ge=1, le=1440)


def _validate_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValidationFailed(
            "Sirf http/https URLs monitor ho sakte hain "
            "(file://, javascript: etc. nahi).")
    return url.strip()


def _dump(m: SiteMonitor) -> dict:
    return {
        "id": m.id,
        "name": m.name,
        "url": m.url,
        "interval_minutes": m.interval_minutes,
        "enabled": m.enabled,
        "last_checked_at": (
            m.last_checked_at.isoformat() if m.last_checked_at else None),
        "last_status": m.last_status,
        "last_http_status": m.last_http_status,
        "last_latency_ms": m.last_latency_ms,
        "last_error": m.last_error,
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


async def _get_owned(db, org_id: str, monitor_id: str) -> SiteMonitor:
    m = await db.get(SiteMonitor, monitor_id)
    if not m or m.organization_id != org_id:
        raise NotFound("Monitor")
    return m


@router.get("")
async def list_monitors(ctx: ViewDep, db: DbSession) -> list[dict]:
    rows = (await db.scalars(
        select(SiteMonitor)
        .where(SiteMonitor.organization_id == ctx.org_id)
        .order_by(SiteMonitor.created_at.desc())
    )).all()
    return [_dump(m) for m in rows]


@router.post("", status_code=201)
async def create_monitor(body: MonitorIn, ctx: ManageDep,
                         db: DbSession) -> dict:
    url = _validate_url(body.url)
    now = datetime.now(timezone.utc)
    m = SiteMonitor(
        id=str(uuid.uuid4()),
        organization_id=ctx.org_id,
        name=body.name.strip(),
        url=url,
        interval_minutes=body.interval_minutes,
        enabled=True,
        created_by=ctx.user_id,
        created_at=now,
    )
    db.add(m)
    await record_audit(
        db, organization_id=ctx.org_id, action="monitor.create",
        actor_user_id=ctx.user_id, entity="site_monitor", entity_id=m.id,
        detail={"name": m.name, "url": m.url[:300]},
    )
    await db.commit()
    return _dump(m)


@router.delete("/{monitor_id}")
async def delete_monitor(monitor_id: str, ctx: ManageDep,
                         db: DbSession) -> dict:
    m = await _get_owned(db, ctx.org_id, monitor_id)
    await db.execute(
        SiteMonitorCheck.__table__.delete().where(
            SiteMonitorCheck.monitor_id == m.id))
    await db.delete(m)
    await record_audit(
        db, organization_id=ctx.org_id, action="monitor.delete",
        actor_user_id=ctx.user_id, entity="site_monitor", entity_id=m.id,
        detail={"name": m.name},
    )
    await db.commit()
    return {"deleted": True}


@router.post("/{monitor_id}/check")
async def check_now(monitor_id: str, ctx: ManageDep,
                    db: DbSession) -> dict:
    """Manual probe right now — same logic as the background loop."""
    m = await _get_owned(db, ctx.org_id, monitor_id)
    now = datetime.now(timezone.utc)
    result = await monitors_mod.probe(m.url)
    await monitors_mod.apply_probe(db, m, result, now)
    await record_audit(
        db, organization_id=ctx.org_id, action="monitor.check",
        actor_user_id=ctx.user_id, entity="site_monitor", entity_id=m.id,
        detail={"result": result["status"],
                "http_status": result["http_status"]},
    )
    await db.commit()
    return {"monitor": _dump(m), "result": result}


@router.get("/{monitor_id}/checks")
async def check_history(monitor_id: str, ctx: ViewDep, db: DbSession,
                        limit: int = 50) -> list[dict]:
    m = await _get_owned(db, ctx.org_id, monitor_id)
    rows = (await db.scalars(
        select(SiteMonitorCheck)
        .where(SiteMonitorCheck.monitor_id == m.id)
        .order_by(SiteMonitorCheck.checked_at.desc())
        .limit(min(max(limit, 1), 200))
    )).all()
    return [{
        "checked_at": r.checked_at.isoformat() if r.checked_at else None,
        "status": r.status,
        "http_status": r.http_status,
        "latency_ms": r.latency_ms,
        "error": r.error,
    } for r in rows]
