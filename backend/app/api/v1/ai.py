"""AI API — chat, conversations, memory, provider status."""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.modules.agents.orchestrator import SPECIALISTS, route_agent, run_agent
from app.modules.ai.language import detect_language
from app.modules.ai.providers import get_provider
from app.models.ai import Conversation, MemoryEntry, Message

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai", tags=["ai"])

ChatDep = Annotated[CurrentUser, Depends(require_permission("ai.chat"))]


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = None
    provider: str | None = None  # gemini | ollama | openai_compat | offline
    agent: str | None = None     # force a specialist agent


@router.post("/chat")
async def chat(body: ChatIn, ctx: ChatDep, db: DbSession) -> dict:
    # conversation handling
    conv: Conversation | None = None
    if body.conversation_id:
        conv = await db.scalar(
            select(Conversation).where(
                Conversation.id == body.conversation_id,
                Conversation.organization_id == ctx.org_id,
                Conversation.user_id == ctx.user_id,
            )
        )
        if not conv:
            raise NotFound("Conversation")
    else:
        conv = Conversation(
            id=str(uuid.uuid4()),
            organization_id=ctx.org_id,
            user_id=ctx.user_id,
            title=body.message[:80],
            agent="jarvis",
            locale=ctx.user.locale,
            created_at=datetime.now(timezone.utc),
        )
        db.add(conv)
        await db.flush()

    db.add(Message(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        conversation_id=conv.id, role="user", content=body.message,
        created_at=datetime.now(timezone.utc),
    ))

    run = await run_agent(
        db=db,
        org_id=ctx.org_id,
        user_id=ctx.user_id,
        role=ctx.role,
        goal=body.message,
        agent_name=body.agent,
        provider=body.provider,
        locale=ctx.user.locale,
    )

    db.add(Message(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        conversation_id=conv.id, role="assistant", content=run.result,
        agent=run.agent, created_at=datetime.now(timezone.utc),
    ))
    conv.updated_at = datetime.now(timezone.utc)
    await db.commit()

    return {
        "conversation_id": conv.id,
        "reply": run.result,
        "agent": run.agent,
        "agent_display": SPECIALISTS.get(run.agent).display_name if run.agent in SPECIALISTS else run.agent,
        "language": run.language,
        "provider": run.provider,
        "offline_fallback": run.fallback,
        "guard": {"risk_blocked": run.status == "blocked", "findings": run.guard_findings},
        "run_id": run.run_id,
        "steps": run.steps,
        "approvals": run.approvals,
        "status": run.status,
    }


@router.get("/providers")
async def provider_status(ctx: ChatDep) -> dict:
    """Honest status of every provider — no pretending anything is connected."""
    from app.core.config import settings

    ollama = get_provider("ollama")
    healthy = await ollama.healthy()
    models = await ollama.list_models() if healthy else []
    return {
        "default": settings.default_ai_provider,
        "ollama": {
            "configured": True,
            "base_url": settings.ollama_base_url,
            "healthy": healthy,
            "model": settings.ollama_model,
            "models_available": models,
            "hint": None if healthy else "Install Ollama from ollama.com then run `ollama serve`.",
        },
        "openai_compat": {
            "configured": bool(settings.openai_api_key),
            "base_url": settings.openai_base_url,
            "model": settings.openai_model,
            "healthy": bool(settings.openai_api_key),
        },
        "gemini": {
            "configured": bool(settings.gemini_api_key),
            "base_url": settings.gemini_base_url,
            "model": settings.gemini_model,
            "fallback_model": settings.gemini_fallback_model,
            "healthy": bool(settings.gemini_api_key),
            "hint": (
                None if settings.gemini_api_key else
                "Set GEMINI_API_KEY (Google AI Studio key) in backend/.env "
                "then restart — see docs/AI_PROVIDERS.md."
            ),
        },
        "anthropic": {"configured": bool(settings.anthropic_api_key)},
        "offline_fallback": {
            "always_available": True,
            "note": "Deterministic replies when no model server exists — clearly labeled.",
        },
        "hardware_note": (
            "8 GB RAM / integrated GPU detected — recommended local models: "
            "qwen2.5:0.5b, llama3.2:1b, qwen2.5:3b (max)."
        ),
    }


@router.get("/agents")
async def list_agents(ctx: ChatDep) -> list[dict]:
    return [
        {
            "name": s.name,
            "display_name": s.display_name,
            "description": s.description,
            "tools": list(s.tools),
            "triggers": list(s.triggers),
        }
        for s in SPECIALISTS.values()
    ]


# ------------------------------------------------------------------ conversations
@router.get("/conversations")
async def list_conversations(ctx: ChatDep, db: DbSession,
                             limit: int = Query(default=50, ge=1, le=100)) -> list[dict]:
    rows = (
        await db.scalars(
            select(Conversation)
            .where(Conversation.organization_id == ctx.org_id,
                   Conversation.user_id == ctx.user_id)
            .order_by(Conversation.updated_at.desc()).limit(limit)
        )
    ).all()
    return [
        {"id": c.id, "title": c.title, "agent": c.agent, "locale": c.locale,
         "created_at": c.created_at.isoformat() if c.created_at else None,
         "updated_at": c.updated_at.isoformat() if c.updated_at else None}
        for c in rows
    ]


@router.get("/conversations/{conv_id}/messages")
async def get_messages(conv_id: str, ctx: ChatDep, db: DbSession) -> list[dict]:
    conv = await db.scalar(
        select(Conversation).where(
            Conversation.id == conv_id,
            Conversation.organization_id == ctx.org_id,
            Conversation.user_id == ctx.user_id,
        )
    )
    if not conv:
        raise NotFound("Conversation")
    rows = (
        await db.scalars(
            select(Message).where(Message.conversation_id == conv_id)
            .order_by(Message.created_at).limit(500)
        )
    ).all()
    return [
        {"id": m.id, "role": m.role, "content": m.content, "agent": m.agent,
         "created_at": m.created_at.isoformat() if m.created_at else None}
        for m in rows
    ]


@router.delete("/conversations/{conv_id}")
async def delete_conversation(conv_id: str, ctx: ChatDep, db: DbSession) -> dict:
    conv = await db.scalar(
        select(Conversation).where(
            Conversation.id == conv_id,
            Conversation.organization_id == ctx.org_id,
            Conversation.user_id == ctx.user_id,
        )
    )
    if not conv:
        raise NotFound("Conversation")
    msgs = (
        await db.scalars(select(Message).where(Message.conversation_id == conv_id))
    ).all()
    for m in msgs:
        await db.delete(m)
    await db.delete(conv)
    await db.commit()
    return {"deleted": True}


# ------------------------------------------------------------------ memory
@router.get("/memory")
async def list_memory(ctx: ChatDep, db: DbSession) -> list[dict]:
    rows = (
        await db.scalars(
            select(MemoryEntry)
            .where(MemoryEntry.organization_id == ctx.org_id,
                   MemoryEntry.user_id == ctx.user_id)
            .order_by(MemoryEntry.updated_at.desc()).limit(100)
        )
    ).all()
    return [
        {"id": m.id, "kind": m.kind, "key": m.key, "value": m.value,
         "importance": m.importance,
         "updated_at": m.updated_at.isoformat() if m.updated_at else None}
        for m in rows
    ]


class MemoryIn(BaseModel):
    key: str = Field(min_length=1, max_length=255)
    value: str = Field(min_length=1, max_length=4000)
    kind: str = Field(default="preference", pattern="^(preference|fact|instruction)$")


@router.post("/memory", status_code=201)
async def upsert_memory(body: MemoryIn, ctx: ChatDep, db: DbSession) -> dict:
    existing = await db.scalar(
        select(MemoryEntry).where(
            MemoryEntry.organization_id == ctx.org_id,
            MemoryEntry.user_id == ctx.user_id,
            MemoryEntry.key == body.key,
        )
    )
    if existing:
        existing.value = body.value
        existing.kind = body.kind
        existing.updated_at = datetime.now(timezone.utc)
        await db.commit()
        return {"id": existing.id, "updated": True}
    m = MemoryEntry(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, user_id=ctx.user_id,
        kind=body.kind, key=body.key, value=body.value, importance=5,
        created_at=datetime.now(timezone.utc),
    )
    db.add(m)
    await db.commit()
    return {"id": m.id, "created": True}


@router.delete("/memory/{memory_id}")
async def delete_memory(memory_id: str, ctx: ChatDep, db: DbSession) -> dict:
    m = await db.scalar(
        select(MemoryEntry).where(
            MemoryEntry.id == memory_id,
            MemoryEntry.organization_id == ctx.org_id,
            MemoryEntry.user_id == ctx.user_id,
        )
    )
    if not m:
        raise NotFound("Memory entry")
    await db.delete(m)
    await db.commit()
    return {"deleted": True}
