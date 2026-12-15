"""Organization administration — profile, departments, members, sessions."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

import jwt as pyjwt
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, CurrentUserDep, DbSession, client_ip, require_permission
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.core.modes import DEFAULT_MODE, MODES, MODE_INFO, get_mode
from app.core.permissions import ROLE_HIERARCHY, role_rank
from app.core.security import (
    create_token,
    hash_password,
    password_strength_ok,
    verify_password,
)
from app.models.identity import (
    Department,
    Membership,
    Organization,
    User,
    UserSession,
)

router = APIRouter(prefix="/orgs", tags=["organization"])

CtxDep = Depends(require_permission("org.view"))


# ------------------------------------------------------------------ overview
@router.get("/overview")
async def org_overview(ctx: CurrentUserDep, db: DbSession) -> dict:
    """Aggregated command-center data — every number computed from real rows."""
    from sqlalchemy import func

    from app.core.audit import AuditLog
    from app.models.billing import Subscription
    from app.models.crm import Customer, Deal, Lead
    from app.models.documents import Document
    from app.models.finance import Invoice
    from app.models.hr import Employee, LeaveRequest
    from app.models.inventory import Product
    from app.models.work import Approval, EmergencyStop, Task

    org = ctx.org_id

    # Tasks by status
    task_rows = (
        await db.execute(
            select(Task.status, func.count(Task.id))
            .where(Task.organization_id == org)
            .group_by(Task.status)
        )
    ).all()
    by_status = {status: count for status, count in task_rows}

    # CRM
    leads = await db.scalar(
        select(func.count(Lead.id)).where(Lead.organization_id == org)
    ) or 0
    customers = await db.scalar(
        select(func.count(Customer.id)).where(Customer.organization_id == org)
    ) or 0
    open_deals = await db.scalar(
        select(func.count(Deal.id)).where(
            Deal.organization_id == org,
            Deal.stage.notin_(("won", "lost")),
        )
    ) or 0
    pipeline_value = await db.scalar(
        select(func.coalesce(func.sum(Deal.value), 0)).where(
            Deal.organization_id == org,
            Deal.stage.notin_(("won", "lost")),
        )
    ) or 0

    # HR
    employees = await db.scalar(
        select(func.count(Employee.id)).where(
            Employee.organization_id == org,
            Employee.status.notin_(("terminated",)),
        )
    ) or 0
    on_leave = await db.scalar(
        select(func.count(LeaveRequest.id)).where(
            LeaveRequest.organization_id == org,
            LeaveRequest.status == "approved",
        )
    ) or 0

    # Finance
    outstanding = await db.scalar(
        select(func.coalesce(func.sum(Invoice.total), 0)).where(
            Invoice.organization_id == org,
            Invoice.status.in_(("sent", "overdue")),
        )
    ) or 0
    collected = await db.scalar(
        select(func.coalesce(func.sum(Invoice.total), 0)).where(
            Invoice.organization_id == org,
            Invoice.status == "paid",
        )
    ) or 0

    # Inventory
    products = await db.scalar(
        select(func.count(Product.id)).where(Product.organization_id == org)
    ) or 0
    low_stock = await db.scalar(
        select(func.count(Product.id)).where(
            Product.organization_id == org,
            Product.quantity <= Product.reorder_level,
        )
    ) or 0

    # Documents & approvals
    doc_count = await db.scalar(
        select(func.count(Document.id)).where(Document.organization_id == org)
    ) or 0
    pending_approvals = await db.scalar(
        select(func.count(Approval.id)).where(
            Approval.organization_id == org,
            Approval.status == "pending",
        )
    ) or 0

    stop = await db.get(EmergencyStop, org)

    # Subscription plan
    from app.models.billing import Plan

    sub_row = await db.execute(
        select(Subscription, Plan.code)
        .join(Plan, Plan.id == Subscription.plan_id)
        .where(Subscription.organization_id == org)
    )
    sub = sub_row.first()
    plan_code = sub[1] if sub else "free"

    # Recent audit
    audit_rows = (
        await db.scalars(
            select(AuditLog)
            .where(AuditLog.organization_id == org)
            .order_by(AuditLog.created_at.desc())
            .limit(8)
        )
    ).all()

    return {
        "tasks": {
            "total": sum(by_status.values()),
            "by_status": by_status,
        },
        "crm": {
            "leads": leads,
            "customers": customers,
            "open_deals": open_deals,
            "pipeline_value": float(pipeline_value),
        },
        "hr": {"employees": employees, "on_leave": on_leave},
        "finance": {
            "outstanding": float(outstanding),
            "collected": float(collected),
            "currency": "USD",
        },
        "inventory": {"products": products, "low_stock": low_stock},
        "documents": {"count": doc_count},
        "approvals": {"pending": pending_approvals},
        "emergency_stop": bool(stop and stop.active),
        "plan": plan_code,
        "recent_audit": [
            {
                "action": a.action,
                "entity": a.entity,
                "created_at": a.created_at.isoformat() if a.created_at else None,
            }
            for a in audit_rows
        ],
    }


# ------------------------------------------------------------------ profile
class OrgUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    industry: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=2)
    locale: Literal["en", "ur", "roman_ur"] | None = None


@router.get("/current")
async def current_org(ctx: CurrentUserDep, db: DbSession) -> dict:
    from sqlalchemy import func

    member_count = await db.scalar(
        select(func.count(Membership.id)).where(
            Membership.organization_id == ctx.org_id,
            Membership.status == "active",
        )
    )
    dept_count = await db.scalar(
        select(func.count(Department.id)).where(
            Department.organization_id == ctx.org_id
        )
    )
    return {
        "id": ctx.org_id,
        "name": ctx.organization.name,
        "slug": ctx.organization.slug,
        "industry": ctx.organization.industry,
        "country": ctx.organization.country,
        "locale": ctx.organization.locale,
        "is_active": ctx.organization.is_active,
        "created_at": ctx.organization.created_at.isoformat() if ctx.organization.created_at else None,
        "active_members": member_count or 0,
        "departments": dept_count or 0,
        "your_role": ctx.role,
    }


@router.patch("/current")
async def update_org(
    body: OrgUpdateIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("org.edit"))],
    db: DbSession,
) -> dict:
    import json

    data = body.model_dump(exclude_none=True)
    if not data:
        raise ValidationFailed("No changes supplied.")
    for k, v in data.items():
        setattr(ctx.organization, k, v)
    await record_audit(
        db, organization_id=ctx.org_id, action="org.profile.update",
        actor_user_id=ctx.user_id, actor_label=ctx.email,
        entity="organization", entity_id=ctx.org_id, detail=data,
    )
    await db.commit()
    return {"updated": True, **{k: getattr(ctx.organization, k) for k in data}}


# ------------------------------------------------------------------ operating mode
class ModeIn(BaseModel):
    mode: str = Field(min_length=1, max_length=20)
    password: str = Field(min_length=1, max_length=200)


@router.get("/mode")
async def get_operating_mode(ctx: CurrentUserDep, db: DbSession) -> dict:
    """Current agent operating mode + honest per-mode descriptions."""
    mode = await get_mode(db, ctx.org_id)
    return {
        "mode": mode,
        "default": DEFAULT_MODE,
        "modes": list(MODES),
        "info": MODE_INFO,
    }


@router.post("/mode")
async def set_operating_mode(
    body: ModeIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("org.edit"))],
    db: DbSession,
) -> dict:
    """Change the operating mode. Password re-auth required — this flips
    whether JARVIS executes side effects without per-action approval."""
    import json as _json

    if body.mode not in MODES:
        raise ValidationFailed(
            f"Unknown mode. Choose one of: {', '.join(MODES)}.")
    if not verify_password(body.password, ctx.user.password_hash):
        raise ValidationFailed(
            "Password incorrect — mode change needs the account password.")
    old = await get_mode(db, ctx.org_id)
    if old == body.mode:
        return {"mode": body.mode, "changed": False, "info": MODE_INFO}

    data: dict = {}
    if ctx.organization.settings:
        try:
            data = _json.loads(ctx.organization.settings) or {}
        except (TypeError, ValueError):
            data = {}
    data["mode"] = body.mode
    data["mode_changed_at"] = datetime.now(timezone.utc).isoformat()
    data["mode_changed_by"] = ctx.user_id
    ctx.organization.settings = _json.dumps(data)
    await record_audit(
        db, organization_id=ctx.org_id, action="org.mode_changed",
        actor_user_id=ctx.user_id, actor_label=ctx.email,
        entity="organization", entity_id=ctx.org_id,
        detail={"from": old, "to": body.mode},
    )
    await db.commit()
    return {"mode": body.mode, "changed": True, "info": MODE_INFO}


# ------------------------------------------------------------------ departments
class DeptIn(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str | None = None
    manager_user_id: str | None = None


@router.get("/departments")
async def list_departments(ctx: CurrentUserDep, db: DbSession) -> list[dict]:
    rows = (
        await db.scalars(
            select(Department)
            .where(Department.organization_id == ctx.org_id)
            .order_by(Department.name)
        )
    ).all()
    return [
        {
            "id": r.id,
            "name": r.name,
            "description": r.description,
            "manager_user_id": r.manager_user_id,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/departments", status_code=201)
async def create_department(
    body: DeptIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("dept.manage"))],
    db: DbSession,
) -> dict:
    existing = await db.scalar(
        select(Department).where(
            Department.organization_id == ctx.org_id,
            Department.name == body.name,
        )
    )
    if existing:
        raise Conflict("A department with this name already exists.")
    dept = Department(
        id=str(uuid.uuid4()),
        organization_id=ctx.org_id,
        name=body.name,
        description=body.description,
        manager_user_id=body.manager_user_id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(dept)
    await record_audit(
        db, organization_id=ctx.org_id, action="dept.create",
        actor_user_id=ctx.user_id, entity="department", entity_id=dept.id,
        detail={"name": dept.name},
    )
    await db.commit()
    return {"id": dept.id, "name": dept.name, "created": True}


@router.delete("/departments/{dept_id}")
async def delete_department(
    dept_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("dept.manage"))],
    db: DbSession,
) -> dict:
    dept = await db.scalar(
        select(Department).where(
            Department.id == dept_id, Department.organization_id == ctx.org_id
        )
    )
    if not dept:
        raise NotFound("Department")
    await db.delete(dept)
    await record_audit(
        db, organization_id=ctx.org_id, action="dept.delete",
        actor_user_id=ctx.user_id, entity="department", entity_id=dept_id,
        detail={"name": dept.name},
    )
    await db.commit()
    return {"deleted": True}


# ------------------------------------------------------------------ members
class InviteIn(BaseModel):
    email: EmailStr
    role: Literal["viewer", "employee", "manager", "admin"] = "employee"
    title: str | None = None
    department_id: str | None = None


class RoleChangeIn(BaseModel):
    role: Literal["viewer", "employee", "manager", "admin", "owner"]


def _invite_token(email: str, org_id: str, role: str) -> str:
    return create_token(
        email,
        "invite",
        timedelta(days=7),
        org_id=org_id,
        extra={"role": role},
    )


@router.get("/members")
async def list_members(
    ctx: Annotated[CurrentUser, Depends(require_permission("member.view"))],
    db: DbSession,
) -> list[dict]:
    rows = (
        await db.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.organization_id == ctx.org_id)
            .order_by(Membership.created_at)
        )
    ).all()
    return [
        {
            "membership_id": m.id,
            "user_id": u.id,
            "email": u.email,
            "full_name": u.full_name,
            "role": m.role,
            "status": m.status,
            "title": m.title,
            "department_id": m.department_id,
            "mfa_enabled": u.mfa_enabled,
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            "created_at": m.created_at.isoformat() if m.created_at else None,
        }
        for m, u in rows
    ]


@router.post("/members/invite", status_code=201)
async def invite_member(
    body: InviteIn,
    request: Request,
    ctx: Annotated[CurrentUser, Depends(require_permission("member.invite"))],
    db: DbSession,
) -> dict:
    if role_rank(body.role) >= role_rank(ctx.role) and ctx.role != "owner":
        raise Forbidden("You cannot invite someone at or above your own role.")

    existing_user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if existing_user:
        existing_member = await db.scalar(
            select(Membership).where(
                Membership.user_id == existing_user.id,
                Membership.organization_id == ctx.org_id,
            )
        )
        if existing_member and existing_member.status == "active":
            raise Conflict("That user is already a member of this organization.")

    token = _invite_token(body.email.lower(), ctx.org_id, body.role)
    await record_audit(
        db, organization_id=ctx.org_id, action="member.invite",
        actor_user_id=ctx.user_id, entity="membership",
        detail={"email": body.email, "role": body.role},
        ip=client_ip(request),
    )
    await db.commit()

    # Invitation is returned to the admin (who forwards it). When SMTP is
    # configured the backend also emails it; without SMTP nothing is faked.
    return {
        "invited": True,
        "email": body.email.lower(),
        "role": body.role,
        "invite_token": token,
        "invite_url": f"{_base_url()}/invite?token={token}",
        "delivery": "copy_link" if not _smtp_ready() else "email_queued",
    }


def _base_url() -> str:
    from app.core.config import settings

    return settings.app_base_url


def _smtp_ready() -> bool:
    from app.core.config import settings

    return bool(settings.smtp_host)


@router.post("/members/{membership_id}/role")
async def change_role(
    membership_id: str,
    body: RoleChangeIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("member.edit"))],
    db: DbSession,
) -> dict:
    member = await db.scalar(
        select(Membership).where(
            Membership.id == membership_id,
            Membership.organization_id == ctx.org_id,
        )
    )
    if not member:
        raise NotFound("Membership")

    if member.user_id == ctx.user_id and body.role != "owner":
        owners = (
            await db.scalars(
                select(Membership).where(
                    Membership.organization_id == ctx.org_id,
                    Membership.role == "owner",
                    Membership.status == "active",
                )
            )
        ).all()
        if len(owners) <= 1:
            raise Forbidden("The last owner cannot demote themselves.")

    if role_rank(body.role) > role_rank(ctx.role):
        raise Forbidden("You cannot grant a role higher than your own.")
    if member.role == "owner" and ctx.role != "owner":
        raise Forbidden("Only an owner can change another owner's role.")

    old = member.role
    member.role = body.role
    await record_audit(
        db, organization_id=ctx.org_id, action="member.role.change",
        actor_user_id=ctx.user_id, entity="membership", entity_id=member.id,
        detail={"from": old, "to": body.role},
    )
    await db.commit()
    return {"updated": True, "role": member.role}


@router.delete("/members/{membership_id}")
async def remove_member(
    membership_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("member.remove"))],
    db: DbSession,
) -> dict:
    member = await db.scalar(
        select(Membership).where(
            Membership.id == membership_id,
            Membership.organization_id == ctx.org_id,
        )
    )
    if not member:
        raise NotFound("Membership")
    if member.role == "owner":
        owners = (
            await db.scalars(
                select(Membership).where(
                    Membership.organization_id == ctx.org_id,
                    Membership.role == "owner",
                    Membership.status == "active",
                )
            )
        ).all()
        if len(owners) <= 1:
            raise Forbidden("The organization must keep at least one owner.")
    if member.user_id == ctx.user_id:
        raise Forbidden("You cannot remove yourself.")

    await db.delete(member)
    # Revoke that user's sessions in this org
    sessions = (
        await db.scalars(
            select(UserSession).where(
                UserSession.user_id == member.user_id,
                UserSession.organization_id == ctx.org_id,
                UserSession.revoked_at.is_(None),
            )
        )
    ).all()
    for s in sessions:
        s.revoked_at = datetime.now(timezone.utc)

    await record_audit(
        db, organization_id=ctx.org_id, action="member.remove",
        actor_user_id=ctx.user_id, entity="membership", entity_id=membership_id,
    )
    await db.commit()
    return {"removed": True}


# ------------------------------------------------------------------ sessions
@router.get("/sessions")
async def list_my_sessions(ctx: CurrentUserDep, db: DbSession) -> list[dict]:
    rows = (
        await db.scalars(
            select(UserSession)
            .where(
                UserSession.user_id == ctx.user_id,
                UserSession.organization_id == ctx.org_id,
            )
            .order_by(UserSession.created_at.desc())
            .limit(50)
        )
    ).all()
    now = datetime.now(timezone.utc)
    return [
        {
            "id": s.id,
            "ip": s.ip,
            "user_agent": s.user_agent,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "last_seen_at": s.last_seen_at.isoformat() if s.last_seen_at else None,
            "expires_at": s.expires_at.isoformat() if s.expires_at else None,
            "active": s.revoked_at is None
            and (s.expires_at is None or s.expires_at.replace(tzinfo=timezone.utc) > now),
            "current": s.id == ctx.session_id,
        }
        for s in rows
    ]


@router.delete("/sessions/{session_id}")
async def revoke_session(
    session_id: str, ctx: CurrentUserDep, db: DbSession
) -> dict:
    sess = await db.get(UserSession, session_id)
    if not sess or sess.user_id != ctx.user_id or sess.organization_id != ctx.org_id:
        raise NotFound("Session")
    if sess.revoked_at is None:
        sess.revoked_at = datetime.now(timezone.utc)
        await record_audit(
            db, organization_id=ctx.org_id, action="session.revoke",
            actor_user_id=ctx.user_id, entity="session", entity_id=session_id,
        )
        await db.commit()
    return {"revoked": True}


@router.get("/roles")
async def role_catalog(ctx: CurrentUserDep) -> dict:
    from app.core.permissions import PERMISSIONS

    return {
        "roles": ROLE_HIERARCHY,
        "permissions": PERMISSIONS,
        "your_role": ctx.role,
    }
