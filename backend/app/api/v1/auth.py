"""Authentication API — register, login, MFA, refresh, logout, invitations."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

import jwt as pyjwt
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, update

from app.core.audit import record_audit
from app.core.config import settings
from app.core.deps import CurrentUser, CurrentUserDep, DbSession, client_ip
from app.core.errors import AppError, Conflict, Unauthorized, ValidationFailed
from app.core.ratelimit import limit_auth
from app.core.security import (
    create_token,
    decode_token,
    encrypt_secret,
    hash_password,
    issue_token_pair,
    mfa_provisioning_uri,
    mfa_secret_generate,
    mfa_verify,
    password_strength_ok,
    verify_password,
)
from app.models.billing import Plan, Subscription
from app.models.identity import Membership, Organization, User, UserSession

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15


# ------------------------------------------------------------------ schemas
class RegisterIn(BaseModel):
    organization_name: str = Field(min_length=2, max_length=255)
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)
    full_name: str = Field(min_length=2, max_length=255)
    locale: Literal["en", "ur", "roman_ur"] = "en"
    country: str | None = Field(default=None, max_length=2)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class MfaVerifyIn(BaseModel):
    temp_token: str
    code: str = Field(min_length=6, max_length=8)


class RefreshIn(BaseModel):
    refresh_token: str


class AcceptInviteIn(BaseModel):
    invite_token: str
    password: str
    full_name: str = Field(min_length=2, max_length=255)


class InviteInfoOut(BaseModel):
    email: str
    role: str
    organization: str | None = None


class MfaCodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=8)


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


def _slugify(name: str) -> str:
    import re

    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "org"
    return f"{base}-{uuid.uuid4().hex[:6]}"


async def _default_plan_id(db) -> str:
    plan = await db.scalar(select(Plan).where(Plan.code == "free"))
    if plan:
        return plan.id
    # Seed minimal free plan if seeding was skipped
    plan = Plan(
        id=str(uuid.uuid4()),
        code="free",
        name="Free",
        price_monthly=0,
        price_yearly=0,
        trial_days=0,
        limits={"seats": 3, "ai_tokens_month": 50_000, "workflows": 3,
                "storage_mb": 256, "agent_runs_month": 20},
        features=["AI assistant (local)", "Tasks & projects", "Basic CRM"],
        sort_order=0,
    )
    db.add(plan)
    await db.flush()
    return plan.id


async def _create_session(
    db, user: User, org_id: str, ip: str | None, user_agent: str | None
) -> UserSession:
    sid = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    sess = UserSession(
        id=sid,
        user_id=user.id,
        organization_id=org_id,
        ip=ip,
        user_agent=(user_agent or "")[:512] or None,
        created_at=now,
        expires_at=now + timedelta(days=settings.jwt_refresh_ttl_days),
        last_seen_at=now,
    )
    db.add(sess)
    await db.flush()
    return sess


async def _issue(ctx_db, user: User, org_id: str, role: str, sid: str) -> TokenOut:
    pair = issue_token_pair(user_id=user.id, org_id=org_id, role=role, session_id=sid)
    return TokenOut(
        **pair,
        expires_in=settings.jwt_access_ttl_min * 60,
    )


# ------------------------------------------------------------------ register
@router.post("/register", response_model=TokenOut, status_code=201)
async def register(body: RegisterIn, request: Request, db: DbSession) -> TokenOut:
    limit_auth(request)

    ok, msg = password_strength_ok(body.password)
    if not ok:
        raise ValidationFailed(msg)

    existing = await db.scalar(select(User).where(User.email == body.email.lower()))
    if existing:
        # Do not reveal much; but a duplicate must be actionable for the owner.
        raise Conflict("An account with this email already exists.")

    user = User(
        id=str(uuid.uuid4()),
        email=body.email.lower(),
        password_hash=hash_password(body.password),
        full_name=body.full_name,
        locale=body.locale,
        is_active=True,
        created_at=datetime.now(timezone.utc),
    )
    org = Organization(
        id=str(uuid.uuid4()),
        name=body.organization_name,
        slug=_slugify(body.organization_name),
        country=body.country,
        locale=body.locale,
        is_active=True,
        created_at=datetime.now(timezone.utc),
    )
    membership = Membership(
        id=str(uuid.uuid4()),
        organization_id=org.id,
        user_id=user.id,
        role="owner",
        status="active",
        created_at=datetime.now(timezone.utc),
    )
    plan_id = await _default_plan_id(db)
    subscription = Subscription(
        id=str(uuid.uuid4()),
        organization_id=org.id,
        plan_id=plan_id,
        status="active",
        provider="none",
        period_start=datetime.now(timezone.utc),
        created_at=datetime.now(timezone.utc),
    )
    db.add_all([user, org, membership, subscription])
    await db.flush()

    sess = await _create_session(
        db, user, org.id, client_ip(request), request.headers.get("user-agent")
    )
    await record_audit(
        db,
        organization_id=org.id,
        action="auth.register",
        actor_user_id=user.id,
        actor_label=user.email,
        entity="organization",
        entity_id=org.id,
        detail={"org_name": org.name},
        ip=client_ip(request),
    )
    await db.commit()
    return await _issue(db, user, org.id, "owner", sess.id)


# ------------------------------------------------------------------ login
@router.post("/login")
async def login(body: LoginIn, request: Request, db: DbSession) -> dict:
    limit_auth(request)

    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    now = datetime.now(timezone.utc)

    if user and user.locked_until and user.locked_until.replace(tzinfo=timezone.utc) > now:
        raise AppError(
            429,
            f"Account temporarily locked after too many failed attempts. "
            f"Try again after {user.locked_until.strftime('%H:%M UTC')}.",
            type_="account-locked",
            title="Account Locked",
        )

    if not user or not verify_password(body.password, user.password_hash):
        if user:
            user.failed_logins = (user.failed_logins or 0) + 1
            if user.failed_logins >= MAX_FAILED_LOGINS:
                user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
                user.failed_logins = 0
            await db.commit()
        # Constant-ish response to avoid user enumeration
        raise Unauthorized("Invalid email or password.")

    if not user.is_active:
        raise Unauthorized("Account is disabled. Contact your administrator.")

    if user.mfa_enabled:
        temp = create_token(
            user.id,
            "mfa",
            timedelta(minutes=10),
            extra={"stage": "mfa"},
        )
        return {"mfa_required": True, "temp_token": temp}

    return await _login_success(db, user, request)


async def _login_success(db, user: User, request: Request) -> dict:
    membership = await db.scalar(
        select(Membership).where(
            Membership.user_id == user.id, Membership.status == "active"
        )
    )
    if not membership:
        raise Unauthorized("No active organization membership. Accept an invitation first.")

    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = datetime.now(timezone.utc)
    sess = await _create_session(
        db, user, membership.organization_id,
        client_ip(request), request.headers.get("user-agent"),
    )
    await record_audit(
        db,
        organization_id=membership.organization_id,
        action="auth.login",
        actor_user_id=user.id,
        actor_label=user.email,
        entity="session",
        entity_id=sess.id,
        ip=client_ip(request),
    )
    await db.commit()
    tokens = await _issue(db, user, membership.organization_id, membership.role, sess.id)
    return {"mfa_required": False, **tokens.model_dump()}


@router.post("/mfa/verify")
async def mfa_verify_endpoint(body: MfaVerifyIn, request: Request, db: DbSession) -> dict:
    limit_auth(request)
    try:
        payload = decode_token(body.temp_token, "mfa")
    except pyjwt.PyJWTError:
        raise Unauthorized("Invalid or expired MFA challenge.")

    user = await db.get(User, payload["sub"])
    if not user or not user.is_active or not user.mfa_enabled:
        raise Unauthorized("MFA challenge not valid.")

    secret = _decrypt_mfa(user)
    if not secret or not mfa_verify(secret, body.code):
        raise Unauthorized("Incorrect verification code.")

    return await _login_success(db, user, request)


def _decrypt_mfa(user: User) -> str | None:
    if not user.mfa_secret_enc:
        return None
    from app.core.security import decrypt_secret

    try:
        return decrypt_secret(user.mfa_secret_enc)
    except ValueError:
        return None


# ------------------------------------------------------------------ MFA setup
@router.post("/mfa/setup")
async def mfa_setup(ctx: CurrentUserDep, db: DbSession) -> dict:
    """Stage a new TOTP secret; activated only after /mfa/enable confirms a code."""
    secret = mfa_secret_generate()
    ctx.user.mfa_secret_enc = encrypt_secret(secret)
    await db.commit()
    return {
        "secret": secret,
        "provisioning_uri": mfa_provisioning_uri(secret, ctx.email),
        "note": "Scan with an authenticator app, then POST /auth/mfa/enable with a code.",
    }


@router.post("/mfa/enable")
async def mfa_enable(body: MfaCodeIn, ctx: CurrentUserDep, db: DbSession) -> dict:
    secret = _decrypt_mfa(ctx.user)
    if not secret:
        raise AppError(400, "Run /auth/mfa/setup first.", type_="mfa-not-staged")
    if not mfa_verify(secret, body.code):
        raise Unauthorized("Incorrect code — MFA was not enabled.")
    ctx.user.mfa_enabled = True
    await record_audit(
        db, organization_id=ctx.org_id, action="auth.mfa.enable",
        actor_user_id=ctx.user_id, actor_label=ctx.email, ip=None,
    )
    await db.commit()
    return {"mfa_enabled": True}


@router.post("/mfa/disable")
async def mfa_disable(body: MfaCodeIn, ctx: CurrentUserDep, db: DbSession) -> dict:
    secret = _decrypt_mfa(ctx.user)
    if not ctx.user.mfa_enabled:
        raise AppError(400, "MFA is not enabled.", type_="mfa-not-enabled")
    if not secret or not mfa_verify(secret, body.code):
        raise Unauthorized("Incorrect code.")
    ctx.user.mfa_enabled = False
    ctx.user.mfa_secret_enc = None
    await record_audit(
        db, organization_id=ctx.org_id, action="auth.mfa.disable",
        actor_user_id=ctx.user_id, actor_label=ctx.email,
    )
    await db.commit()
    return {"mfa_enabled": False}


# ------------------------------------------------------------------ refresh / logout
@router.post("/refresh", response_model=TokenOut)
async def refresh(body: RefreshIn, request: Request, db: DbSession) -> TokenOut:
    limit_auth(request)
    try:
        payload = decode_token(body.refresh_token, "refresh")
    except pyjwt.PyJWTError:
        raise Unauthorized("Invalid or expired refresh token.")

    sess = await db.get(UserSession, payload.get("sid", ""))
    now = datetime.now(timezone.utc)
    if not sess or sess.revoked_at is not None:
        raise Unauthorized("Session revoked.")
    if sess.expires_at and sess.expires_at.replace(tzinfo=timezone.utc) < now:
        raise Unauthorized("Session expired.")

    user = await db.get(User, payload["sub"])
    if not user or not user.is_active:
        raise Unauthorized("Account inactive.")

    sess.last_seen_at = now
    await db.commit()

    # Rotation: same sid, new tokens
    role = payload.get("role") or "employee"
    membership = await db.scalar(
        select(Membership).where(
            Membership.user_id == user.id,
            Membership.organization_id == payload.get("org"),
            Membership.status == "active",
        )
    )
    if membership:
        role = membership.role
    return await _issue(db, user, payload.get("org"), role, sess.id)


@router.post("/logout")
async def logout(ctx: CurrentUserDep, db: DbSession) -> dict:
    sess = await db.get(UserSession, ctx.session_id)
    if sess and sess.revoked_at is None:
        sess.revoked_at = datetime.now(timezone.utc)
        await record_audit(
            db, organization_id=ctx.org_id, action="auth.logout",
            actor_user_id=ctx.user_id, actor_label=ctx.email,
            entity="session", entity_id=ctx.session_id,
        )
        await db.commit()
    return {"logged_out": True}


# ------------------------------------------------------------------ invitations
@router.get("/invite-info", response_model=InviteInfoOut)
async def invite_info(token: str, request: Request, db: DbSession) -> InviteInfoOut:
    """Validate an invite token early so /invite can show WHO was invited.

    Public by design (the invitee has no account yet) — returns only what
    the invite itself carries: email, role, organization name.
    """
    limit_auth(request)
    try:
        payload = decode_token(token, "invite")
    except pyjwt.PyJWTError:
        raise Unauthorized("Invitation invalid or expired.")
    org = await db.scalar(
        select(Organization).where(Organization.id == payload["org"]))
    return InviteInfoOut(
        email=payload["sub"].lower(),
        role=payload.get("role", "employee"),
        organization=org.name if org else None,
    )


@router.post("/accept-invite")
async def accept_invite(body: AcceptInviteIn, request: Request, db: DbSession) -> TokenOut:
    limit_auth(request)
    ok, msg = password_strength_ok(body.password)
    if not ok:
        raise ValidationFailed(msg)

    try:
        payload = decode_token(body.invite_token, "invite")
    except pyjwt.PyJWTError:
        raise Unauthorized("Invitation invalid or expired.")

    email = payload["sub"].lower()
    org_id = payload["org"]
    role = payload.get("role", "employee")

    user = await db.scalar(select(User).where(User.email == email))
    if user and user.password_hash and user.is_active:
        raise Conflict("This email already has an active account — please log in instead.")

    now = datetime.now(timezone.utc)
    if not user:
        user = User(
            id=str(uuid.uuid4()),
            email=email,
            password_hash=hash_password(body.password),
            full_name=body.full_name,
            is_active=True,
            created_at=now,
        )
        db.add(user)
        await db.flush()
    else:
        user.password_hash = hash_password(body.password)
        user.full_name = body.full_name
        user.is_active = True

    membership = await db.scalar(
        select(Membership).where(
            Membership.user_id == user.id, Membership.organization_id == org_id
        )
    )
    if not membership:
        membership = Membership(
            id=str(uuid.uuid4()),
            organization_id=org_id,
            user_id=user.id,
            role=role,
            status="active",
            created_at=now,
        )
        db.add(membership)
    else:
        membership.status = "active"
        membership.role = role

    org = await db.get(Organization, org_id)
    if not org:
        raise Unauthorized("Organization no longer exists.")

    sess = await _create_session(
        db, user, org_id, client_ip(request), request.headers.get("user-agent")
    )
    await record_audit(
        db, organization_id=org_id, action="auth.invite.accept",
        actor_user_id=user.id, actor_label=user.email, ip=client_ip(request),
    )
    await db.commit()
    return await _issue(db, user, org_id, role, sess.id)


# ------------------------------------------------------------------ current user
@router.get("/me")
async def me(ctx: CurrentUserDep) -> dict:
    from app.core.permissions import PERMISSIONS, has_permission

    return {
        "user": {
            "id": ctx.user_id,
            "email": ctx.email,
            "full_name": ctx.user.full_name,
            "locale": ctx.user.locale,
            "mfa_enabled": ctx.user.mfa_enabled,
            "last_login_at": ctx.user.last_login_at.isoformat() if ctx.user.last_login_at else None,
        },
        "organization": {
            "id": ctx.org_id,
            "name": ctx.organization.name,
            "slug": ctx.organization.slug,
            "locale": ctx.organization.locale,
        },
        "role": ctx.role,
        "permissions": sorted(p for p in PERMISSIONS if has_permission(ctx.role, p)),
        "session_id": ctx.session_id,
    }
