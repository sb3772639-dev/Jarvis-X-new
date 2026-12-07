"""Security Center API — audit log search, security posture, sessions."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select

from app.core.audit import AuditLog
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import NotFound

router = APIRouter(prefix="/security", tags=["security"])

ViewDep = Annotated[CurrentUser, Depends(require_permission("security.view"))]
ManageDep = Annotated[CurrentUser, Depends(require_permission("security.manage"))]


@router.get("/audit-logs")
async def audit_logs(
    ctx: ViewDep,
    db: DbSession,
    action: str | None = None,
    actor: str | None = None,
    entity: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict:
    q = select(AuditLog).where(AuditLog.organization_id == ctx.org_id)
    if action:
        q = q.where(AuditLog.action == action)
    if actor:
        q = q.where((AuditLog.actor_user_id == actor) | (AuditLog.actor_label.ilike(f"%{actor}%")))
    if entity:
        q = q.where(AuditLog.entity == entity)
    total = await db.scalar(select(func.count()).select_from(q.subquery()))
    rows = (
        await db.scalars(
            q.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset)
        )
    ).all()
    return {
        "total": total or 0,
        "items": [
            {
                "id": a.id, "action": a.action,
                "actor": a.actor_label or a.actor_user_id,
                "entity": a.entity, "entity_id": a.entity_id,
                "detail": a.detail, "ip": a.ip,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in rows
        ],
    }


@router.get("/audit-actions")
async def audit_action_catalog(ctx: ViewDep, db: DbSession) -> list[str]:
    rows = (
        await db.execute(
            select(AuditLog.action)
            .where(AuditLog.organization_id == ctx.org_id)
            .distinct()
            .order_by(AuditLog.action)
        )
    ).scalars()
    return list(rows)


@router.get("/posture")
async def security_posture(ctx: ViewDep, db: DbSession) -> dict:
    """Real security posture computed from actual data — no fake scores."""
    from datetime import datetime, timedelta, timezone

    from app.core.permissions import has_permission
    from app.models.identity import Membership, User, UserSession
    from app.models.work import Approval, EmergencyStop

    now = datetime.now(timezone.utc)
    week_ago = now - timedelta(days=7)

    mfa_total = await db.scalar(
        select(func.count(User.id)).join(
            Membership, Membership.user_id == User.id
        ).where(Membership.organization_id == ctx.org_id, Membership.status == "active")
    ) or 0
    mfa_enabled = await db.scalar(
        select(func.count(User.id)).join(
            Membership, Membership.user_id == User.id
        ).where(
            Membership.organization_id == ctx.org_id,
            Membership.status == "active",
            User.mfa_enabled.is_(True),
        )
    ) or 0

    active_sessions = await db.scalar(
        select(func.count(UserSession.id)).where(
            UserSession.organization_id == ctx.org_id,
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
        )
    ) or 0

    audit_week = await db.scalar(
        select(func.count(AuditLog.id)).where(
            AuditLog.organization_id == ctx.org_id,
            AuditLog.created_at >= week_ago,
        )
    ) or 0

    pending_approvals = await db.scalar(
        select(func.count(Approval.id)).where(
            Approval.organization_id == ctx.org_id, Approval.status == "pending"
        )
    ) or 0

    stop = await db.get(EmergencyStop, ctx.org_id)

    failed = await db.scalar(
        select(func.count(AuditLog.id)).where(
            AuditLog.organization_id == ctx.org_id,
            AuditLog.action.in_(["auth.login.failed"]),
            AuditLog.created_at >= week_ago,
        )
    ) or 0

    recommendations: list[str] = []
    if mfa_total and mfa_enabled < mfa_total:
        recommendations.append(
            f"MFA is enabled for {mfa_enabled}/{mfa_total} members — "
            "encourage all admins/owners to enable it (Settings → Security)."
        )
    if pending_approvals:
        recommendations.append(
            f"{pending_approvals} approval request(s) pending — review the Approvals Center."
        )
    if not stop or not stop.active:
        recommendations.append(
            "Emergency stop is OFF. Know where the kill switch is before running "
            "autonomous agent workflows."
        )
    if failed >= 5:
        recommendations.append(
            f"{failed} failed logins this week — review audit logs for brute-force attempts."
        )

    return {
        "mfa": {"enabled": mfa_enabled, "total_members": mfa_total},
        "active_sessions": active_sessions,
        "audit_events_week": audit_week,
        "failed_logins_week": failed,
        "pending_approvals": pending_approvals,
        "emergency_stop_active": bool(stop and stop.active),
        "your_role": ctx.role,
        "recommendations": recommendations,
    }
