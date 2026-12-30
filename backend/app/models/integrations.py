"""Integration models — OAuth connections, webhooks, MCP tool registry."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

UUID = String(36)


class IntegrationConnection(Base):
    """A configured third-party connection (real OAuth or API key).

    status='not_configured' until real credentials exist — never faked.
    """

    __tablename__ = "integration_connections"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    provider: Mapped[str] = mapped_column(String(50), index=True)
    # google_calendar | gmail | outlook | m365 | gdrive | dropbox | slack |
    # discord | shopify | wordpress | hubspot | xero | jira | asana | mcp
    status: Mapped[str] = mapped_column(String(20), default="not_configured", index=True)
    # not_configured | awaiting_auth | connected | error | disabled
    scopes: Mapped[list] = mapped_column(JSON, default=list)
    credentials_enc: Mapped[str | None] = mapped_column(Text, nullable=True)  # Fernet
    meta: Mapped[dict] = mapped_column(JSON, default=dict)  # account email, ids...
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WebhookEndpoint(Base):
    __tablename__ = "webhook_endpoints"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    name: Mapped[str] = mapped_column(String(255))
    url: Mapped[str] = mapped_column(String(2048))
    events: Mapped[list] = mapped_column(JSON, default=list)
    secret_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_status: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class McpTool(Base):
    """Registered MCP-compatible tool exposed to the agent orchestrator."""

    __tablename__ = "mcp_tools"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    name: Mapped[str] = mapped_column(String(100))
    transport: Mapped[str] = mapped_column(String(20), default="http")
    # http (remote Streamable HTTP); local stdio is not implemented yet.
    endpoint: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    command: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    allowed_tools: Mapped[list] = mapped_column(JSON, default=list)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class McpServer(Base):
    """Remote MCP connection with discovered catalog and encrypted auth."""

    __tablename__ = "mcp_servers"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    name: Mapped[str] = mapped_column(String(100))
    transport: Mapped[str] = mapped_column(String(20), default="http")
    # "http" = remote Streamable HTTP (endpoint); "stdio" = local
    # subprocess spawned with argv JSON (command). stdio runs only after
    # the same register/probe/allowlist/activate flow as http servers.
    endpoint: Mapped[str] = mapped_column(String(2048))
    command: Mapped[str | None] = mapped_column(Text, nullable=True)
    auth_token_enc: Mapped[str | None] = mapped_column(Text, nullable=True)
    discovered_tools: Mapped[list] = mapped_column(JSON, default=list)
    allowed_tools: Mapped[list] = mapped_column(JSON, default=list)
    connection_status: Mapped[str] = mapped_column(String(20), default="not_checked")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
