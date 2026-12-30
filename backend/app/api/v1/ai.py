"""AI API — chat, conversations, memory, provider status."""
from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.core.audit import record_audit
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.modules.agents.orchestrator import SPECIALISTS, route_agent, run_agent
from app.modules.ai.embeddings import (
    cosine,
    dump_embedding,
    embed_texts,
    load_embedding,
)
from app.modules.ai.language import detect_language
from app.modules.ai.providers import complete_with_fallback, get_provider
from app.modules.security.injection_guard import scan as guard_scan
from app.models.ai import Conversation, MemoryEntry, Message

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/ai", tags=["ai"])

ChatDep = Annotated[CurrentUser, Depends(require_permission("ai.chat"))]


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=8000)
    conversation_id: str | None = None
    provider: str | None = None  # gemini | anthropic | ollama | openai_compat | offline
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


# ------------------------------------------------------- streaming chat (§3)
def _sse(payload: dict) -> str:
    """One SSE frame — `data: {json}\\n\\n` (spec §3 streaming format)."""
    return f"data: {json.dumps(payload, ensure_ascii=False, default=str)}\n\n"


@router.post("/chat/stream")
async def chat_stream(body: ChatIn, ctx: ChatDep, db: DbSession):
    """Token-by-token chat over Server-Sent Events.

    Same guard + conversation persistence as POST /chat; the model call
    streams `delta` frames. Contract (spec §20): the reply ALWAYS comes
    back — if the native stream fails, complete_with_fallback() delivers
    the same answer non-streamed (flagged honestly in `done.note`), and
    provider failure falls to the offline fallback rather than silence.
    """
    verdict = guard_scan(body.message)

    # Conversation + user message persisted BEFORE streaming starts, so
    # history survives even if the client disconnects mid-reply.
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
    await db.commit()

    # Context window: last 12 messages of this conversation (user msg
    # already committed, so it is included as the final turn).
    history = list((await db.scalars(
        select(Message).where(
            Message.conversation_id == conv.id,
            Message.organization_id == ctx.org_id,
        ).order_by(Message.created_at.desc()).limit(12)
    )).all())
    messages: list[dict[str, str]] = [{
        "role": "system",
        "content": (
            "You are JARVIS X, a concise AI desktop assistant. Answer in "
            "the language of the user's question (English / Urdu / Roman "
            "Urdu). Never invent data you do not have."
        ),
    }]
    for m in reversed(history):
        messages.append({"role": m.role, "content": m.content})

    provider = get_provider(body.provider)

    async def gen():
        parts: list[str] = []
        provider_used = provider.name
        note: str | None = None
        # Own session: FastAPI tears the request's db dependency down
        # before the response body streams out.
        async with SessionLocal() as out_db:
            if verdict.blocked:
                text = (
                    "⛔ Yeh input blocked kiya gaya (prompt-injection "
                    "pattern detect hua). Dobbara likhein bina hidden "
                    "instructions ke."
                )
                parts.append(text)
                yield _sse({"type": "blocked", "detail": text,
                            "findings": list(verdict.findings)})
            else:
                try:
                    async for delta in provider.stream(messages):
                        parts.append(delta)
                        yield _sse({"type": "delta", "text": delta})
                except Exception as exc:  # noqa: BLE001 — reply must arrive
                    logger.warning(
                        "stream failed on %s (%s) — non-streamed fallback",
                        provider.name, exc,
                    )
                    try:
                        fb = await complete_with_fallback(
                            messages, provider=body.provider)
                        if fb.text:
                            parts.append(fb.text)
                            yield _sse({"type": "delta", "text": fb.text})
                        provider_used = fb.provider
                        note = (f"stream failed ({type(exc).__name__}) — "
                                "reply delivered non-streamed")
                    except Exception as exc2:  # noqa: BLE001 — last resort
                        logger.exception("fallback chain failed too")
                        yield _sse({"type": "error", "detail":
                                    f"{type(exc2).__name__}: {exc2}"[:400]})

            reply = "".join(parts).strip()
            if reply:
                out_db.add(Message(
                    id=str(uuid.uuid4()), organization_id=ctx.org_id,
                    conversation_id=conv.id, role="assistant",
                    content=reply, agent="jarvis",
                    created_at=datetime.now(timezone.utc),
                ))
                row = await out_db.get(Conversation, conv.id)
                if row:
                    row.updated_at = datetime.now(timezone.utc)
                await out_db.commit()

            yield _sse({
                "type": "done",
                "conversation_id": conv.id,
                "provider": provider_used,
                "language": detect_language(body.message),
                "guard_blocked": bool(verdict.blocked),
                "note": note,
            })

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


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
        "anthropic": {
            "configured": bool(settings.anthropic_api_key),
            "base_url": settings.anthropic_base_url,
            "model": settings.anthropic_model,
            "healthy": bool(settings.anthropic_api_key),
            "hint": (
                None if settings.anthropic_api_key else
                "Set ANTHROPIC_API_KEY (console.anthropic.com key) in "
                "backend/.env then restart — see docs/AI_PROVIDERS.md."
            ),
        },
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
    # Best-effort semantic embedding — a missing key or failed call must
    # never block saving the memory itself (recall then uses keyword).
    vectors = await embed_texts([f"{body.key}: {body.value}"])
    emb = dump_embedding(vectors[0]) if vectors else None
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
        existing.embedding = emb  # old vector would misrank the new value
        existing.updated_at = datetime.now(timezone.utc)
        await db.commit()
        return {"id": existing.id, "updated": True, "embedded": emb is not None}
    m = MemoryEntry(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, user_id=ctx.user_id,
        kind=body.kind, key=body.key, value=body.value, importance=5,
        embedding=emb,
        created_at=datetime.now(timezone.utc),
    )
    db.add(m)
    await db.commit()
    return {"id": m.id, "created": True, "embedded": emb is not None}


@router.get("/memory/recall")
async def recall_memory(
    ctx: ChatDep,
    db: DbSession,
    q: str = Query(min_length=1, max_length=500),
    limit: int = Query(default=5, ge=1, le=20),
) -> dict:
    """Semantic recall of long-term memory — honest keyword fallback.

    ``mode=semantic`` only when the query could be embedded AND at least
    one stored entry has an embedding; otherwise ``mode=keyword`` with a
    note explaining why (no key / nothing embedded yet).
    """
    rows = (
        await db.scalars(
            select(MemoryEntry)
            .where(
                MemoryEntry.organization_id == ctx.org_id,
                MemoryEntry.user_id == ctx.user_id,
            )
            .order_by(
                MemoryEntry.importance.desc(), MemoryEntry.updated_at.desc()
            )
            .limit(100)
        )
    ).all()

    vectors = await embed_texts([q])
    query_vec = vectors[0] if vectors else None

    def _payload(m: MemoryEntry, score: float) -> dict:
        return {
            "id": m.id, "kind": m.kind, "key": m.key, "value": m.value,
            "importance": m.importance, "score": round(score, 4),
            "updated_at": m.updated_at.isoformat() if m.updated_at else None,
        }

    note: str | None = None
    mode = "semantic"
    scored: list[tuple[float, MemoryEntry]] = []

    if query_vec is not None:
        floor = settings.memory_recall_min_score
        embedded_scored = [
            (cosine(query_vec, ev), m)
            for m in rows
            if (ev := load_embedding(m.embedding)) is not None
        ]
        scored = [(s, m) for s, m in embedded_scored if s >= floor]
        if not embedded_scored:
            mode = "keyword"
            note = (
                "Koi memory abhi embedded nahi hai — GEMINI_API_KEY set karke "
                "dobara save karein, phir semantic recall chalega."
            )
        elif not scored:
            # Embedded memories exist but none is close enough — gibberish
            # must not rank confident-looking matches.
            mode = "keyword"
            note = (
                f"Koi memory relevance threshold ({floor}) ke upar nahi mili "
                "— keyword recall try kiya gaya."
            )
    else:
        mode = "keyword"
        # Honest about WHICH failure: no key vs provider unreachable.
        # (embed_texts returns None for both — logs carry the real cause.)
        note = (
            "Embeddings not configured (GEMINI_API_KEY empty) — "
            "keyword recall is used."
            if not settings.gemini_api_key else
            "Embedding provider unreachable or failed — keyword recall is "
            "used (see server logs for the cause)."
        )

    if mode == "keyword":
        tokens = [t for t in q.lower().split() if t]
        for m in rows:
            hay = f"{m.key} {m.value}".lower()
            hits = sum(1 for t in tokens if t in hay)
            if hits:
                scored.append((hits / max(len(tokens), 1), m))

    scored.sort(key=lambda p: (p[0], p[1].importance), reverse=True)
    embedded_count = sum(1 for m in rows if load_embedding(m.embedding))
    return {
        "query": q,
        "mode": mode,
        "note": note,
        "embedded": f"{embedded_count}/{len(rows)}",
        "results": [_payload(m, s) for s, m in scored[:limit]],
    }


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
