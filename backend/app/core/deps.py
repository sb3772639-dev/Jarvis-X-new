"""FastAPI dependencies — current user/org resolution & permission guards."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

import jwt as pyjwt
from fastapi import Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_session
from app.core.errors import Forbidden, Unauthorized
from app.core.permissions import has_permission, role_rank
from app.core.security import decode_token
from app.models.identity import Membership, Organization, User, UserSession

DbSession = Annotated[AsyncSession, Depends(get_session)]


class CurrentUser:
    """Resolved authenticated context (never taken from request body)."""

    def __init__(
        self,
        *,
        user: User,
        membership: Membership,
        organization: Organization,
        session_id: str,
        role: str,
    ) -> None:
        self.user = user
        self.membership = membership
        self.organization = organization
        self.session_id = session_id
        self.role = role

    @property
    def user_id(self) -> str:
        return self.user.id

    @property
    def org_id(self) -> str:
        return self.organization.id

    @property
    def email(self) -> str:
        return self.user.email


def _extract_bearer(request: Request, authorization: str | None) -> str:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    # Desktop agent / server-to-server token path
    agent_token = request.headers.get("X-Agent-Token", "")
    if agent_token and settings.desktop_agent_token and agent_token == settings.desktop_agent_token:
        return ""
    raise Unauthorized("Missing bearer token.")


async def get_current_user(
    request: Request,
    db: DbSession,
    authorization: Annotated[str | None, Header()] = None,
) -> CurrentUser:
    token = _extract_bearer(request, authorization)
    if not token:
        raise Unauthorized("Missing bearer token.")

    try:
        payload = decode_token(token, "access")
    except pyjwt.ExpiredSignatureError:
        raise Unauthorized("Access token expired. Please refresh.")
    except pyjwt.PyJWTError:
        raise Unauthorized("Invalid access token.")

    user_id: str = payload["sub"]
    session_id: str = payload.get("sid", "")

    user = await db.get(User, user_id)
    if not user or not user.is_active:
        raise Unauthorized("Account is inactive or disabled.")

    # Session must exist, not be revoked, not expired
    if session_id:
        sess = await db.get(UserSession, session_id)
        now = datetime.now(timezone.utc)
        if not sess or sess.revoked_at is not None:
            raise Unauthorized("Session revoked. Please log in again.")
        if sess.expires_at and sess.expires_at.replace(tzinfo=timezone.utc) < now:
            raise Unauthorized("Session expired. Please log in again.")

    org_id = payload.get("org")
    if not org_id:
        raise Unauthorized("Token missing organization context.")

    membership = await db.scalar(
        select(Membership).where(
            Membership.user_id == user_id,
            Membership.organization_id == org_id,
            Membership.status == "active",
        )
    )
    if not membership:
        raise Forbidden("You are not an active member of this organization.")

    organization = await db.get(Organization, org_id)
    if not organization or not organization.is_active:
        raise Forbidden("Organization is inactive.")

    ctx = CurrentUser(
        user=user,
        membership=membership,
        organization=organization,
        session_id=session_id,
        role=membership.role,
    )
    request.state.user_id = user.id
    request.state.org_id = org_id
    return ctx


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]


def require_permission(permission: str):
    """Dependency factory enforcing an RBAC permission for the current org."""

    async def _guard(ctx: CurrentUserDep) -> CurrentUser:
        if not has_permission(ctx.role, permission):
            raise Forbidden(
                f"Your role '{ctx.role}' lacks the '{permission}' permission."
            )
        return ctx

    return _guard


def require_min_role(min_role: str):
    async def _guard(ctx: CurrentUserDep) -> CurrentUser:
        if role_rank(ctx.role) < role_rank(min_role):
            raise Forbidden(f"This action requires at least the '{min_role}' role.")
        return ctx

    return _guard


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None
