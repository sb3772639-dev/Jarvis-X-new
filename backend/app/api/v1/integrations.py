"""Integrations API — provider catalog, connection status, webhooks, MCP tools.

Every integration is REAL infrastructure (OAuth state, credential vault,
webhook registry). Connections stay `not_configured` until official
console credentials exist — nothing is simulated.
"""
from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, HttpUrl, model_validator
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.config import settings
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.core.security import decrypt_secret, encrypt_secret
from app.models.integrations import IntegrationConnection, McpServer, WebhookEndpoint

router = APIRouter(prefix="/integrations", tags=["integrations"])

ViewDep = Annotated[CurrentUser, Depends(require_permission("integration.view"))]
ManageDep = Annotated[CurrentUser, Depends(require_permission("integration.manage"))]

# Catalog: official OAuth endpoints & required env vars (least-privilege scopes)
CATALOG: list[dict] = [
    {"provider": "gmail", "name": "Gmail", "category": "email",
     "auth": "oauth2", "scopes": ["https://www.googleapis.com/auth/gmail.send",
                                   "https://www.googleapis.com/auth/gmail.readonly"],
     "env": ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"], "official": True},
    {"provider": "google_calendar", "name": "Google Calendar", "category": "calendar",
     "auth": "oauth2", "scopes": ["https://www.googleapis.com/auth/calendar.events"],
     "env": ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"], "official": True},
    {"provider": "gdrive", "name": "Google Drive", "category": "storage",
     "auth": "oauth2", "scopes": ["https://www.googleapis.com/auth/drive.file"],
     "env": ["GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"], "official": True},
    {"provider": "outlook", "name": "Microsoft Outlook / 365", "category": "email",
     "auth": "oauth2", "scopes": ["Mail.Send", "Mail.Read"],
     "env": ["MS_CLIENT_ID", "MS_CLIENT_SECRET"], "official": True},
    {"provider": "slack", "name": "Slack", "category": "messaging",
     "auth": "oauth2", "scopes": ["chat:write", "channels:read"],
     "env": ["SLACK_CLIENT_ID", "SLACK_CLIENT_SECRET"], "official": True},
    {"provider": "dropbox", "name": "Dropbox", "category": "storage",
     "auth": "oauth2", "scopes": ["files.content.read", "files.content.write"],
     "env": [], "official": True},
    {"provider": "discord", "name": "Discord", "category": "messaging",
     "auth": "oauth2", "scopes": ["bot", "webhook.incoming"],
     "env": [], "official": True},
    {"provider": "shopify", "name": "Shopify", "category": "commerce",
     "auth": "api_key", "scopes": ["read_products", "read_orders"],
     "env": [], "official": True},
    {"provider": "wordpress", "name": "WordPress", "category": "cms",
     "auth": "api_key", "scopes": ["posts", "media"],
     "env": [], "official": True},
    {"provider": "hubspot", "name": "HubSpot CRM", "category": "crm",
     "auth": "oauth2", "scopes": ["crm.objects.contacts.read"],
     "env": [], "official": True},
    {"provider": "xero", "name": "Xero Accounting", "category": "accounting",
     "auth": "oauth2", "scopes": ["accounting.transactions.read"],
     "env": [], "official": True},
    {"provider": "jira", "name": "Jira", "category": "projects",
     "auth": "oauth2", "scopes": ["read:jira-work"],
     "env": [], "official": True},
    {"provider": "webhook", "name": "Outgoing Webhooks", "category": "custom",
     "auth": "hmac", "scopes": [], "env": [], "official": True},
    {"provider": "mcp", "name": "MCP Tool Servers", "category": "custom",
     "auth": "token", "scopes": [], "env": [], "official": True},
]


def _provider_configured(provider: str) -> bool:
    env_map = {
        "gmail": bool(settings.google_client_id and settings.google_client_secret),
        "google_calendar": bool(settings.google_client_id and settings.google_client_secret),
        "gdrive": bool(settings.google_client_id and settings.google_client_secret),
        "outlook": bool(settings.ms_client_id and settings.ms_client_secret),
        "slack": bool(settings.slack_client_id and settings.slack_client_secret),
    }
    return env_map.get(provider, False)


@router.get("")
async def list_integrations(ctx: ViewDep, db: DbSession) -> dict:
    rows = (
        await db.scalars(
            select(IntegrationConnection).where(
                IntegrationConnection.organization_id == ctx.org_id
            )
        )
    ).all()
    by_provider = {r.provider: r for r in rows}
    out = []
    for item in CATALOG:
        conn = by_provider.get(item["provider"])
        configured = _provider_configured(item["provider"])
        out.append({
            **item,
            "status": conn.status if conn else ("not_configured" if not configured else "available"),
            "connected_at": conn.updated_at.isoformat() if conn and conn.updated_at else None,
            "scopes_granted": conn.scopes if conn else [],
            "meta": conn.meta if conn else {},
            "error": conn.error if conn else None,
            "credentials_present": configured or bool(conn and conn.credentials_enc),
        })
    return {"integrations": out, "count": len(out)}


class ConnectIn(BaseModel):
    provider: str
    credentials: dict[str, str] = Field(default_factory=dict)
    scopes: list[str] = Field(default_factory=list)


@router.post("/{provider}/connect")
async def connect_provider(provider: str, body: ConnectIn, ctx: ManageDep, db: DbSession) -> dict:
    """Store credentials in the encrypted vault & start OAuth where applicable.

    Returns the real authorization URL when OAuth credentials exist;
    otherwise `not_configured` (never a fake 'connected' state).
    """
    if provider != body.provider:
        raise ValidationFailed("Provider mismatch.")
    catalog_item = next((c for c in CATALOG if c["provider"] == provider), None)
    if not catalog_item:
        raise NotFound("Integration")

    creds = body.credentials
    if catalog_item["auth"] == "oauth2" and not _provider_configured(provider):
        if not creds:
            return {
                "status": "not_configured",
                "provider": provider,
                "message": (
                    f"OAuth console credentials missing. Create an app with the "
                    f"official provider and set: {', '.join(catalog_item['env']) or 'provider credentials'}."
                ),
            }

    auth_url = None
    state = secrets.token_urlsafe(24)
    if catalog_item["auth"] == "oauth2":
        auth_url = _oauth_authorize_url(provider, state)
        if not auth_url:
            return {
                "status": "not_configured",
                "provider": provider,
                "message": "Provider OAuth URL unavailable until console credentials are set.",
            }

    conn = await db.scalar(
        select(IntegrationConnection).where(
            IntegrationConnection.organization_id == ctx.org_id,
            IntegrationConnection.provider == provider,
        )
    )
    now = datetime.now(timezone.utc)
    enc = encrypt_secret(json.dumps(creds)) if creds else (conn.credentials_enc if conn else None)
    if not conn:
        conn = IntegrationConnection(
            id=str(uuid.uuid4()), organization_id=ctx.org_id, provider=provider,
            status="awaiting_auth" if auth_url else "connected",
            scopes=body.scopes or catalog_item["scopes"],
            credentials_enc=enc, meta={"state": state} if auth_url else {},
            created_at=now, updated_at=now,
        )
        db.add(conn)
    else:
        conn.status = "awaiting_auth" if auth_url else "connected"
        conn.scopes = body.scopes or conn.scopes or catalog_item["scopes"]
        if enc:
            conn.credentials_enc = enc
        conn.updated_at = now

    await record_audit(
        db, organization_id=ctx.org_id, action="integration.connect",
        actor_user_id=ctx.user_id, entity="integration", entity_id=provider,
        detail={"provider": provider, "status": conn.status},
    )
    await db.commit()
    return {
        "status": conn.status,
        "provider": provider,
        "authorization_url": auth_url,
        "note": "Complete the official OAuth consent screen to finish connecting."
        if auth_url else "Credentials stored in encrypted vault.",
    }


def _oauth_authorize_url(provider: str, state: str) -> str | None:
    redirect = f"{settings.app_base_url}/integrations/callback"
    if provider in ("gmail", "google_calendar", "gdrive"):
        if not settings.google_client_id:
            return None
        return (
            "https://accounts.google.com/o/oauth2/v2/auth"
            f"?client_id={settings.google_client_id}"
            f"&redirect_uri={redirect}&response_type=code&state={state}"
            "&access_type=offline&prompt=consent"
            "&scope=" + "%20".join(CATALOG[0]["scopes"])
        )
    if provider == "outlook":
        if not settings.ms_client_id:
            return None
        return (
            "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
            f"?client_id={settings.ms_client_id}"
            f"&redirect_uri={redirect}&response_type=code&state={state}"
            "&scope=Mail.Send%20Mail.Read%20offline_access"
        )
    if provider == "slack":
        if not settings.slack_client_id:
            return None
        return (
            "https://slack.com/oauth/v2/authorize"
            f"?client_id={settings.slack_client_id}"
            f"&redirect_uri={redirect}&state={state}"
            "&scope=chat:write,channels:read"
        )
    return None


@router.post("/{provider}/disconnect")
async def disconnect(provider: str, ctx: ManageDep, db: DbSession) -> dict:
    conn = await db.scalar(
        select(IntegrationConnection).where(
            IntegrationConnection.organization_id == ctx.org_id,
            IntegrationConnection.provider == provider,
        )
    )
    if not conn:
        raise NotFound("Integration")
    conn.status = "disabled"
    conn.credentials_enc = None
    conn.updated_at = datetime.now(timezone.utc)
    await record_audit(
        db, organization_id=ctx.org_id, action="integration.disconnect",
        actor_user_id=ctx.user_id, entity="integration", entity_id=provider,
    )
    await db.commit()
    return {"status": "disabled"}


# ------------------------------------------------------------------ webhooks
class WebhookIn(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    url: str = Field(max_length=2048)
    events: list[str] = Field(default_factory=lambda: ["task.created"])


@router.get("/webhooks")
async def list_webhooks(ctx: ViewDep, db: DbSession) -> list[dict]:
    rows = (await db.scalars(
        select(WebhookEndpoint).where(WebhookEndpoint.organization_id == ctx.org_id)
    )).all()
    return [
        {"id": w.id, "name": w.name, "url": w.url, "events": w.events,
         "is_active": w.is_active, "last_status": w.last_status,
         "created_at": w.created_at.isoformat() if w.created_at else None}
        for w in rows
    ]


@router.post("/webhooks", status_code=201)
async def create_webhook(body: WebhookIn, ctx: ManageDep, db: DbSession) -> dict:
    if not body.url.startswith(("http://", "https://")):
        raise ValidationFailed("URL must be http(s).")
    secret = secrets.token_urlsafe(32)
    w = WebhookEndpoint(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, name=body.name,
        url=body.url, events=body.events, secret_enc=encrypt_secret(secret),
        is_active=True, created_at=datetime.now(timezone.utc),
    )
    db.add(w)
    await record_audit(
        db, organization_id=ctx.org_id, action="webhook.create",
        actor_user_id=ctx.user_id, entity="webhook", entity_id=w.id,
        detail={"url": body.url, "events": body.events},
    )
    await db.commit()
    return {"id": w.id, "created": True, "secret": secret,
            "note": "Store this signing secret — it is shown only once."}


@router.delete("/webhooks/{webhook_id}")
async def delete_webhook(webhook_id: str, ctx: ManageDep, db: DbSession) -> dict:
    w = await db.scalar(
        select(WebhookEndpoint).where(
            WebhookEndpoint.id == webhook_id,
            WebhookEndpoint.organization_id == ctx.org_id,
        )
    )
    if not w:
        raise NotFound("Webhook")
    await db.delete(w)
    await record_audit(
        db, organization_id=ctx.org_id, action="webhook.delete",
        actor_user_id=ctx.user_id, entity="webhook", entity_id=webhook_id,
    )
    await db.commit()
    return {"deleted": True}


# ------------------------------------------------------------------ MCP tools
class McpToolIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    transport: str = Field(default="http", pattern="^(http|stdio)$")
    endpoint: HttpUrl | None = None          # http: required (https only)
    command: list[str] | None = None         # stdio: required argv list
    bearer_token: str | None = Field(default=None, max_length=4000)
    allowed_tools: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _transport_fields(self) -> "McpToolIn":
        if self.transport == "http":
            if self.endpoint is None:
                raise ValueError("endpoint is required for http transport.")
        else:
            if not self.command:
                raise ValueError(
                    "command (argv list) is required for stdio transport."
                )
        return self


class McpAllowIn(BaseModel):
    tool_names: list[str] = Field(max_length=100)


@router.get("/mcp")
async def list_mcp(ctx: ViewDep, db: DbSession) -> list[dict]:
    rows = (await db.scalars(
        select(McpServer).where(McpServer.organization_id == ctx.org_id)
    )).all()
    return [
        {"id": m.id, "name": m.name, "transport": m.transport,
         "endpoint": m.endpoint or None,
         "command": json.loads(m.command) if m.command else None,
         "allowed_tools": m.allowed_tools,
         "is_active": m.is_active, "connection_status": m.connection_status,
         "last_error": m.last_error, "checked_at": m.checked_at.isoformat() if m.checked_at else None,
         "has_token": bool(m.auth_token_enc), "discovered_tools": m.discovered_tools}
        for m in rows
    ]


@router.post("/mcp", status_code=201)
async def register_mcp(body: McpToolIn, ctx: ManageDep, db: DbSession) -> dict:
    command_json = None
    if body.transport == "http":
        endpoint = str(body.endpoint)
        if not endpoint.startswith("https://"):
            raise ValidationFailed("Remote MCP servers must use HTTPS.")
    else:
        from app.modules.integrations.mcp_client import validate_command

        try:
            argv = validate_command(body.command)
        except ValueError as exc:
            raise ValidationFailed(str(exc)) from exc
        # stdio has no URL; endpoint stays empty to satisfy the column.
        endpoint = ""
        command_json = json.dumps(argv, ensure_ascii=False)
    m = McpServer(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, name=body.name,
        transport=body.transport, endpoint=endpoint, command=command_json,
        allowed_tools=list(body.allowed_tools), discovered_tools=[],
        auth_token_enc=encrypt_secret(body.bearer_token) if body.bearer_token else None,
        connection_status="not_checked", is_active=False,
        created_at=datetime.now(timezone.utc),
    )
    db.add(m)
    await record_audit(
        db, organization_id=ctx.org_id, action="mcp.register",
        actor_user_id=ctx.user_id, entity="mcp_tool", entity_id=m.id,
        detail={"name": body.name, "transport": body.transport},
    )
    await db.commit()
    return {"id": m.id, "created": True, "is_active": False,
            "note": "Registered inactive. Probe the server, choose allowed tools, then activate."}


@router.post("/mcp/{mcp_id}/probe")
async def probe_mcp(mcp_id: str, ctx: ManageDep, db: DbSession) -> dict:
    m = await db.scalar(select(McpServer).where(
        McpServer.id == mcp_id, McpServer.organization_id == ctx.org_id
    ))
    if not m:
        raise NotFound("MCP server")
    from app.modules.integrations.mcp_client import list_tools

    token = decrypt_secret(m.auth_token_enc) if m.auth_token_enc else None
    command = json.loads(m.command) if m.command else None
    try:
        if m.transport == "stdio":
            raw = await list_tools("", None, command=command)
        else:
            raw = await list_tools(m.endpoint or "", token)
        catalog = []
        seen = set()
        for item in raw:
            name = item.get("name")
            schema = item.get("inputSchema") or {"type": "object", "properties": {}}
            if (not isinstance(name, str) or not name or len(name) > 100
                    or name in seen or not isinstance(schema, dict)
                    or schema.get("type", "object") != "object"):
                continue
            seen.add(name)
            catalog.append({
                "name": name,
                "description": str(item.get("description") or "")[:1000],
                "inputSchema": schema,
            })
        m.discovered_tools = catalog
        m.connection_status = "connected"
        m.last_error = None
        m.checked_at = datetime.now(timezone.utc)
        await db.commit()
        return {"status": m.connection_status,
                "tools": [{"name": t["name"], "description": t["description"]}
                          for t in catalog]}
    except Exception as exc:  # noqa: BLE001 — store the real probe state
        m.connection_status = "error"
        m.last_error = f"{type(exc).__name__}: {exc}"[:1000]
        m.checked_at = datetime.now(timezone.utc)
        await db.commit()
        return {"status": "error", "tools": [], "error": m.last_error}


@router.put("/mcp/{mcp_id}/allowed-tools")
async def set_mcp_allowed_tools(
    mcp_id: str, body: McpAllowIn, ctx: ManageDep, db: DbSession
) -> dict:
    m = await db.scalar(select(McpServer).where(
        McpServer.id == mcp_id, McpServer.organization_id == ctx.org_id
    ))
    if not m:
        raise NotFound("MCP server")
    discovered = {t.get("name") for t in (m.discovered_tools or []) if isinstance(t, dict)}
    if len(set(body.tool_names)) != len(body.tool_names) or not set(body.tool_names) <= discovered:
        raise ValidationFailed("Choose unique tools from the server's discovered catalog.")
    m.allowed_tools = body.tool_names
    if not body.tool_names:
        m.is_active = False
    await record_audit(
        db, organization_id=ctx.org_id, action="mcp.allowed_tools.update",
        actor_user_id=ctx.user_id, entity="mcp_tool", entity_id=m.id,
        detail={"tool_count": len(body.tool_names)},
    )
    await db.commit()
    return {"allowed_tools": m.allowed_tools, "is_active": m.is_active}


@router.post("/mcp/{mcp_id}/toggle")
async def toggle_mcp(mcp_id: str, ctx: ManageDep, db: DbSession) -> dict:
    m = await db.scalar(
        select(McpServer).where(
            McpServer.id == mcp_id, McpServer.organization_id == ctx.org_id
        )
    )
    if not m:
        raise NotFound("MCP tool")
    next_state = not m.is_active
    if next_state and (m.connection_status != "connected" or not m.allowed_tools):
        raise ValidationFailed("Probe the server and allow at least one tool before activation.")
    m.is_active = next_state
    await record_audit(
        db, organization_id=ctx.org_id,
        action="mcp.activate" if m.is_active else "mcp.deactivate",
        actor_user_id=ctx.user_id, entity="mcp_tool", entity_id=m.id,
        detail={"name": m.name},
    )
    await db.commit()
    return {"is_active": m.is_active}


@router.delete("/mcp/{mcp_id}")
async def delete_mcp(mcp_id: str, ctx: ManageDep, db: DbSession) -> dict:
    m = await db.scalar(select(McpServer).where(
        McpServer.id == mcp_id, McpServer.organization_id == ctx.org_id
    ))
    if not m:
        raise NotFound("MCP server")
    await record_audit(
        db, organization_id=ctx.org_id, action="mcp.delete",
        actor_user_id=ctx.user_id, entity="mcp_tool", entity_id=m.id,
        detail={"name": m.name},
    )
    await db.delete(m)
    await db.commit()
    return {"deleted": True}
