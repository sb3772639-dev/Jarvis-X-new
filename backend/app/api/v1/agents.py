"""Agent runs, approval gates, emergency stop (Security Center controls)."""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, CurrentUserDep, DbSession, require_permission
from app.core.errors import Conflict, Forbidden, NotFound
from app.models.ai import AgentRun
from app.models.work import Approval, EmergencyStop, TaskGraphRun

logger = logging.getLogger("jarvis.agents")

router = APIRouter(prefix="/agents", tags=["agents"])

ManageDep = Annotated[CurrentUser, Depends(require_permission("ai.chat"))]
ApproveDep = Annotated[CurrentUser, Depends(require_permission("approval.decide"))]
SecurityDep = Annotated[CurrentUser, Depends(require_permission("security.manage"))]


class RunIn(BaseModel):
    goal: str = Field(min_length=3, max_length=4000)
    agent: str | None = None
    provider: str | None = None


@router.post("/run", status_code=201)
async def start_run(body: RunIn, ctx: ManageDep, db: DbSession) -> dict:
    from app.modules.agents.orchestrator import SPECIALISTS, run_agent

    run = await run_agent(
        db=db, org_id=ctx.org_id, user_id=ctx.user_id, role=ctx.role,
        goal=body.goal, agent_name=body.agent, provider=body.provider,
        locale=ctx.user.locale,
    )
    await record_audit(
        db, organization_id=ctx.org_id, action="agent.run",
        actor_user_id=ctx.user_id, entity="agent_run", entity_id=run.run_id,
        detail={"goal": body.goal[:200], "agent": run.agent, "status": run.status},
    )
    await db.commit()
    return {
        "run_id": run.run_id, "agent": run.agent, "status": run.status,
        "result": run.result, "steps": run.steps, "approvals": run.approvals,
        "provider": run.provider, "language": run.language,
    }


@router.get("/runs")
async def list_runs(
    ctx: ManageDep, db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
    status: str | None = None,
) -> list[dict]:
    q = select(AgentRun).where(AgentRun.organization_id == ctx.org_id)
    if status:
        q = q.where(AgentRun.status == status)
    rows = (await db.scalars(q.order_by(AgentRun.started_at.desc()).limit(limit))).all()
    return [
        {
            "id": r.id, "agent": r.agent, "goal": r.goal, "status": r.status,
            "result": (r.result or "")[:500], "error": r.error,
            "started_at": r.started_at.isoformat() if r.started_at else None,
            "finished_at": r.finished_at.isoformat() if r.finished_at else None,
            "steps_count": len(r.steps or []),
        }
        for r in rows
    ]


@router.get("/runs/{run_id}")
async def get_run(run_id: str, ctx: ManageDep, db: DbSession) -> dict:
    r = await db.scalar(
        select(AgentRun).where(AgentRun.id == run_id, AgentRun.organization_id == ctx.org_id)
    )
    if not r:
        raise NotFound("Agent run")
    return {
        "id": r.id, "agent": r.agent, "goal": r.goal, "status": r.status,
        "plan": r.plan, "steps": r.steps, "result": r.result, "error": r.error,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
    }


# ------------------------------------------------------------------ approvals
class DecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]
    reason: str | None = Field(default=None, max_length=1000)


@router.get("/approvals")
async def list_approvals(
    ctx: ManageDep, db: DbSession,
    status: str | None = "pending",
    limit: int = Query(default=50, ge=1, le=200),
) -> list[dict]:
    q = select(Approval).where(Approval.organization_id == ctx.org_id)
    if status and status != "all":
        q = q.where(Approval.status == status)
    rows = (await db.scalars(q.order_by(Approval.created_at.desc()).limit(limit))).all()
    # Non-privileged users only see their own requests
    from app.core.permissions import has_permission

    can_see_all = has_permission(ctx.role, "approval.decide")
    out = []
    for a in rows:
        if not can_see_all and a.requested_by != ctx.user_id:
            continue
        out.append({
            "id": a.id, "action": a.action, "target": a.target,
            "payload": json.loads(a.payload) if a.payload else {},
            "status": a.status, "risk_level": a.risk_level,
            "requested_by": a.requested_by, "requested_by_label": a.requested_by_label,
            "decided_by": a.decided_by, "reason": a.reason,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "expires_at": a.expires_at.isoformat() if a.expires_at else None,
            "can_decide": can_see_all,
        })
    return out


@router.post("/approvals/{approval_id}/decide")
async def decide_approval(
    approval_id: str, body: DecisionIn, ctx: ApproveDep, db: DbSession
) -> dict:
    a = await db.scalar(
        select(Approval).where(
            Approval.id == approval_id, Approval.organization_id == ctx.org_id
        )
    )
    if not a:
        raise NotFound("Approval")
    if a.status != "pending":
        raise Conflict(f"Already {a.status}.")
    if a.expires_at and a.expires_at.replace(tzinfo=timezone.utc) < datetime.now(timezone.utc):
        a.status = "expired"
        await db.commit()
        raise Conflict("This approval request has expired.")

    a.status = body.decision
    a.decided_by = ctx.user_id
    a.decided_at = datetime.now(timezone.utc)
    a.reason = body.reason

    # Execute approved side-effects that were deferred
    executed_note = None
    if body.decision == "approved":
        executed_note = await _execute_approved(ctx, db, a)

    await record_audit(
        db, organization_id=ctx.org_id, action=f"approval.{body.decision}",
        actor_user_id=ctx.user_id, entity="approval", entity_id=a.id,
        detail={"action": a.action, "target": a.target, "reason": body.reason},
    )
    await db.commit()
    return {"status": a.status, "executed": executed_note}


async def _execute_approved(ctx: CurrentUser, db, approval: Approval) -> str | None:
    """Carry out the deferred action after explicit human approval."""
    payload = json.loads(approval.payload) if approval.payload else {}

    if approval.action == "send_email":
        from app.core.config import settings
        from app.services.email import send_email_message

        if not settings.smtp_host:
            # Store in outbox — never claim delivery without SMTP.
            from app.models.work import Approval as _  # noqa: F401
            await _store_outbox(ctx, db, approval, payload)
            return "stored_in_outbox (SMTP not configured — nothing was sent)"
        try:
            await send_email_message(
                to=payload.get("to", ""), subject=payload.get("subject", ""),
                body=payload.get("body", ""), org_id=ctx.org_id,
            )
            return "email_sent"
        except Exception as exc:
            return f"send_failed: {exc}"

    if approval.action == "whatsapp_send":
        from app.modules.whatsapp import send_message

        out = await send_message(payload.get("to", ""),
                                 payload.get("message", ""))
        st = out.get("status")
        if st == "sent":
            mid = out.get("message_id") or "?"
            return f"whatsapp_sent (to={out.get('to')}, id={mid})"
        if st == "not_configured":
            return ("whatsapp_not_configured (keys missing — nothing "
                    "was sent)")
        return f"whatsapp_send_failed: {out.get('error', 'unknown error')}"

    if approval.action == "computer_control":
        # The desktop agent picks approved jobs up from this queue.
        return "queued_for_desktop_agent"

    if approval.action == "social_publish":
        # Approved social post → publish NOW (caption + hashtags go out) —
        # unless a future schedule is set: then the scheduler publishes it.
        from datetime import datetime as _dt, timezone as _tz

        from app.models.social import SocialPost
        from app.modules.social import publish_and_store

        post = await db.get(SocialPost, payload.get("post_id", ""))
        if not post or post.organization_id != ctx.org_id:
            return "social_post_missing"
        if post.status == "published":
            return "social_already_published"
        if post.publish_at:
            pa = (post.publish_at if post.publish_at.tzinfo
                  else post.publish_at.replace(tzinfo=_tz.utc))
            if pa > _dt.now(_tz.utc):
                post.status = "approved"   # waiting for its scheduled time
                return f"social_scheduled ({pa.isoformat()})"
        out = await publish_and_store(db, post)
        detail = ", ".join(
            f"{p}={r.get('status')}" for p, r in (out["results"] or {}).items()
        )
        return f"social_{out['status']} ({detail})"

    if approval.action == "mcp_tool":
        from app.core.errors import EmergencyStopActive
        from app.core.security import decrypt_secret
        from app.models.integrations import McpServer
        from app.modules.integrations.mcp_client import call_tool

        stop = await db.get(EmergencyStop, ctx.org_id)
        if stop and stop.active:
            raise EmergencyStopActive()
        server_id = payload.get("server_id")
        tool_name = payload.get("tool_name")
        arguments = payload.get("arguments")
        server = await db.scalar(select(McpServer).where(
            McpServer.id == server_id,
            McpServer.organization_id == ctx.org_id,
        ))
        if (not server or not server.is_active or server.connection_status != "connected"
                or tool_name not in (server.allowed_tools or [])
                or not isinstance(arguments, dict)):
            raise Conflict("MCP server or tool is no longer enabled.")
        token = decrypt_secret(server.auth_token_enc) if server.auth_token_enc else None
        command = json.loads(server.command) if server.command else None
        result = await call_tool(server.endpoint, tool_name, arguments, token,
                                 command=command)
        payload["execution_result"] = result
        approval.payload = json.dumps(payload, ensure_ascii=False, default=str)[:30_000]
        from app.modules.security.injection_guard import wrap_untrusted

        safe_result = wrap_untrusted(
            json.dumps(result, ensure_ascii=False, default=str)[:1500],
            source=f"MCP server {server.name}",
        )
        return f"MCP tool completed after approval. Untrusted result: {safe_result}"

    if approval.action in ("delete_document", "system_change", "financial_transaction"):
        return "approved_gate_cleared"

    return None


async def _store_outbox(ctx, db, approval, payload) -> None:
    """Persist approved-but-unsent messages for later delivery (no faking)."""
    from app.models.documents import MeetingNote  # reuse? no — use audit detail

    # Store as an audit trail entry with full payload (already audited above);
    # additionally keep a dedicated row via Approval payload update:
    payload["outbox_stored_at"] = datetime.now(timezone.utc).isoformat()
    payload["delivery_status"] = "not_sent_no_smtp"
    approval.payload = json.dumps(payload)


@router.delete("/approvals/{approval_id}")
async def cancel_approval(
    approval_id: str, ctx: ManageDep, db: DbSession
) -> dict:
    a = await db.scalar(
        select(Approval).where(
            Approval.id == approval_id, Approval.organization_id == ctx.org_id
        )
    )
    if not a:
        raise NotFound("Approval")
    if a.requested_by != ctx.user_id:
        from app.core.permissions import has_permission

        if not has_permission(ctx.role, "approval.decide"):
            raise Forbidden("Only the requester or an approver can cancel.")
    if a.status != "pending":
        raise Conflict(f"Already {a.status}.")
    a.status = "cancelled"
    await db.commit()
    return {"status": a.status}


# ------------------------------------------------------------------ emergency stop
@router.get("/emergency-stop")
async def emergency_status(ctx: ManageDep, db: DbSession) -> dict:
    stop = await db.get(EmergencyStop, ctx.org_id)
    return {
        "active": bool(stop and stop.active),
        "reason": stop.reason if stop else None,
        "activated_at": stop.activated_at.isoformat() if stop and stop.activated_at else None,
    }


class StopIn(BaseModel):
    active: bool
    reason: str | None = Field(default=None, max_length=500)


# ------------------------------------------------------------------ desktop agent
def _desktop_org_from_request(request, db):
    """Resolve org for a desktop-agent request.

    Accepts either a signed desktop token (type='desktop', carries org claim)
    or the deployment-wide DESKTOP_AGENT_TOKEN plus an X-Org-Id header.
    Returns (org_id, error_message).
    """
    import jwt as pyjwt

    from app.core.config import settings as st
    from app.core.security import decode_token

    raw = request.headers.get("X-Agent-Token", "")
    if not raw:
        return None, "missing X-Agent-Token"

    try:
        payload = decode_token(raw, "desktop")
        org_id = payload.get("org")
        if not org_id:
            return None, "token missing organization claim"
        return org_id, None
    except Exception:
        pass

    if st.desktop_agent_token and raw == st.desktop_agent_token:
        org_id = request.headers.get("X-Org-Id", "")
        if not org_id:
            return None, "shared agent token requires X-Org-Id header"
        return org_id, None

    return None, "invalid agent token"


class DesktopPairIn(BaseModel):
    machine_name: str | None = None


@router.post("/desktop-token")
async def issue_desktop_token(
    ctx: Annotated[CurrentUser, Depends(require_permission("computer.use"))],
    db: DbSession,
) -> dict:
    """Issue a signed desktop-agent pairing token (org-scoped, 30 days)."""
    from datetime import timedelta

    from app.core.config import settings as st
    from app.core.security import create_token

    if not st.computer_use_enabled:
        from app.core.errors import AppError

        raise AppError(
            409,
            "Computer control is disabled. Set COMPUTER_USE_ENABLED=true and "
            "restart the server before pairing a desktop agent.",
            type_="computer-use-disabled", title="Computer Control Disabled",
        )
    token = create_token(
        "desktop-agent", "desktop", timedelta(days=30), org_id=ctx.org_id
    )
    await record_audit(
        db, organization_id=ctx.org_id, action="agent.desktop_token.issue",
        actor_user_id=ctx.user_id, entity="desktop_token",
        detail={"note": "pairing token issued"},
    )
    await db.commit()
    return {
        "token": token,
        "expires_in_days": 30,
        "usage": "Store as DESKTOP_AGENT_TOKEN in the desktop agent config.",
    }


@router.post("/desktop/pair")
async def desktop_pair(request: Request, body: DesktopPairIn, db: DbSession) -> dict:
    """Pairing handshake called by the desktop agent with its token."""
    org_id, err = _desktop_org_from_request(request, db)
    if not org_id:
        from app.core.errors import Unauthorized

        raise Unauthorized(f"Pairing failed: {err}")

    from app.core.config import settings as st

    org = await db.get(__import__("app.models.identity", fromlist=["Organization"]).Organization, org_id)
    if not org:
        from app.core.errors import Unauthorized

        raise Unauthorized("Pairing failed: organization not found.")

    await record_audit(
        db, organization_id=org_id, action="agent.desktop.pair",
        actor_label=body.machine_name or "desktop-agent",
        entity="desktop_agent", detail={"machine": body.machine_name},
    )
    await db.commit()
    return {
        "paired": True,
        "org_id": org_id,
        "org_name": org.name,
        "computer_use_enabled": st.computer_use_enabled,
        "poll_seconds": 5,
    }


@router.get("/desktop-jobs")
async def desktop_jobs(request: Request, db: DbSession) -> dict:
    """Approved computer-control jobs awaiting local execution."""
    org_id, err = _desktop_org_from_request(request, db)
    if not org_id:
        from app.core.errors import Unauthorized

        raise Unauthorized(err or "unauthorized")

    from app.core.config import settings as st
    from app.models.work import Approval as Ap

    stop = await db.get(EmergencyStop, org_id)
    rows = [] if stop and stop.active else (
        await db.scalars(
            select(Ap).where(
                Ap.organization_id == org_id,
                Ap.action == "computer_control",
                Ap.status == "approved",
            ).order_by(Ap.created_at).limit(20)
        )
    ).all()

    jobs = []
    for a in rows:
        payload = json.loads(a.payload) if a.payload else {}
        if payload.get("dispatched"):
            continue
        payload["dispatched"] = True
        a.payload = json.dumps(payload)
        jobs.append({
            "approval_id": a.id,
            "action": payload.get("action", ""),
            "target": payload.get("target", ""),
            "approved_by": a.decided_by,
        })
    if jobs:
        await db.commit()

    return {
        "org_id": org_id,
        "computer_use_enabled": st.computer_use_enabled,
        "emergency_stop": bool(stop and stop.active),
        "jobs": jobs,
    }


# Capability catalog for the Computer Control page (spec Part 22).
# PARITY-TESTED against desktop/agent.py ACTIONS — a test parses that
# file's ACTIONS dict and fails if this list ever drifts from it.
DESKTOP_ACTION_CATALOG: dict[str, str] = {
    "system_info": "CPU / RAM / OS summary",
    "list_apps": "List installed applications",
    "open_app": "Launch an application by name",
    "open_file": "Open a file with its default application",
    "screenshot": "Capture the screen to a file",
    "type_text": "Type text into the focused window",
    "list_dir": "List the contents of a folder",
    "read_file": "Read a text file",
    "search_files": "Search files by name pattern",
    "preview_organize_files": "Preview extension-based folders for files",
    "organize_files": "Organize top-level files by type (approval required)",
    "create_folder": "Create a new folder",
    "move_file": "Move a file or folder",
    "copy_file": "Copy a file or folder",
    "delete_file": "Delete a file (destructive — approval required)",
    "open_url": "Open a URL in the default browser",
    "close_app": "Close an application",
    "run_command": "Run an approved terminal command",
    "list_windows": "List visible windows (title / process / pid)",
    "focus_window": "Bring a window to the foreground by title",
    "minimize_window": "Minimize a window by title",
    "maximize_window": "Maximize a window by title",
    "close_window": "Close a window gracefully by title (WM_CLOSE)",
}


@router.get("/desktop-actions")
async def desktop_actions(ctx: CurrentUserDep) -> dict:
    """What the paired desktop agent CAN do — honest capability list.

    Every action still requires a server approval (action=
    computer_control) AND a local policy allow in agent.py; the e-stop
    blocks dispatch entirely.
    """
    return {
        "actions": [
            {"action": a, "description": d}
            for a, d in sorted(DESKTOP_ACTION_CATALOG.items())
        ],
        "requires_approval": True,
        "local_policy_can_deny": True,
        "note": ("Har action sirf server approval + agent.py local policy "
                 "allow par chalta hai; Emergency Stop dispatch block karta "
                 "hai."),
    }


class VoiceCommandIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    locale: str | None = None


@router.post("/voice-command")
async def voice_command(body: VoiceCommandIn, request: Request, db: DbSession) -> dict:
    """Run a spoken command captured by the desktop voice daemon.

    Auth: the paired desktop agent token — the same trust level as job
    dispatch. The command executes as the organization's ACTIVE OWNER
    (the rule the workflow scheduler already uses), so a voice command can
    never outrank the organisation's real roles. Everything the orchestrator
    does still applies: injection guard, approval gates, audit, emergency stop.
    """
    org_id, err = _desktop_org_from_request(request, db)
    if not org_id:
        from app.core.errors import Unauthorized

        raise Unauthorized(err or "unauthorized")

    from app.core.errors import EmergencyStopActive
    from app.core.scheduler import _resolve_actor
    from app.modules.agents.orchestrator import run_agent

    stop = await db.get(EmergencyStop, org_id)
    if stop and stop.active:
        return {
            "status": "stopped",
            "emergency_stop": True,
            "reply": "Emergency stop is active — nothing is being run.",
        }

    actor = await _resolve_actor(db, org_id, None)
    if not actor:
        return {
            "status": "error",
            "reply": "This organization has no active owner, so I cannot act.",
        }
    user_id, role = actor

    text = (body.text or "").strip()
    if not text:
        return {"status": "error", "reply": "I did not catch any words."}

    try:
        run = await run_agent(
            db=db, org_id=org_id, user_id=user_id, role=role,
            goal=text, locale=body.locale, voice=True,
        )
    except EmergencyStopActive:
        return {"status": "stopped", "emergency_stop": True,
                "reply": "Emergency stop is active."}
    except Exception as exc:  # noqa: BLE001 — a voice failure must not 500
        logger.exception("voice command failed")
        return {"status": "error",
                "reply": f"Sorry — that command failed ({type(exc).__name__})."}

    if run.run_id:
        await db.commit()

    await record_audit(
        db, organization_id=org_id, action="agent.voice_command",
        actor_user_id=user_id, entity="agent_run", entity_id=run.run_id or None,
        # text + reply so the Voice Assistant page can show the REAL
        # history (spec Part 22) — truncated, never the full transcript.
        detail={"agent": run.agent, "status": run.status,
                "text": text[:200], "reply": (run.result or "")[:300]},
    )
    await db.commit()

    # Only approvals STILL waiting count for the client: in Authorized
    # mode approvals are auto-decided at creation, and returning them
    # here made the voice layer append a false "waiting for approval"
    # note on an action that had already executed.
    pending_approvals: list[str] = []
    if run.approvals:
        waiting = (await db.scalars(
            select(Approval).where(
                Approval.id.in_(list(run.approvals)),
                Approval.organization_id == org_id,
                Approval.status == "pending"))).all()
        pending_approvals = [w.id for w in waiting]

    return {
        "status": run.status,
        "reply": run.result,
        "agent": run.agent,
        "language": run.language,
        "approvals": pending_approvals,
        "emergency_stop": False,
    }


class DesktopResultIn(BaseModel):
    result: dict = Field(default_factory=dict)


@router.post("/desktop-jobs/{approval_id}/result")
async def desktop_job_result(
    approval_id: str, body: DesktopResultIn, request: Request, db: DbSession
) -> dict:
    org_id, err = _desktop_org_from_request(request, db)
    if not org_id:
        from app.core.errors import Unauthorized

        raise Unauthorized(err or "unauthorized")

    a = await db.scalar(
        select(Approval).where(
            Approval.id == approval_id, Approval.organization_id == org_id
        )
    )
    if not a:
        raise NotFound("Approval")
    if a.action != "computer_control" or a.status != "approved":
        raise Conflict("Only approved computer-control jobs can report a result.")
    payload = json.loads(a.payload) if a.payload else {}
    if payload.get("execution_result") is not None:
        raise Conflict("This desktop job already has a reported result.")
    declined = body.result.get("declined") is True
    ok = bool(body.result.get("ok")) and not declined
    payload["execution_result"] = body.result
    payload["executed_at"] = datetime.now(timezone.utc).isoformat()
    a.payload = json.dumps(payload)
    if declined:
        a.status = "rejected"
        a.decided_at = datetime.now(timezone.utc)
        a.reason = str(body.result.get("error") or "Declined by local operator")[:1000]

    await record_audit(
        db, organization_id=org_id,
        action=("agent.desktop.rejected" if declined else
                "agent.desktop.executed" if ok else "agent.desktop.failed"),
        entity="approval", entity_id=approval_id,
        detail={"action": a.action, "target": a.target,
                "result": str(body.result)[:500]},
    )
    await db.commit()
    return {"recorded": True, "ok": ok}


@router.post("/emergency-stop")
async def set_emergency_stop(
    body: StopIn, ctx: SecurityDep, db: DbSession
) -> dict:
    stop = await db.get(EmergencyStop, ctx.org_id)
    if not stop:
        stop = EmergencyStop(organization_id=ctx.org_id, active=False)
        db.add(stop)
    stop.active = body.active
    stop.reason = body.reason
    if body.active:
        stop.activated_by = ctx.user_id
        stop.activated_at = datetime.now(timezone.utc)
        # Cancel pending approvals? No — leave them; stop only blocks execution.
    await record_audit(
        db, organization_id=ctx.org_id,
        action="security.emergency_stop.activate" if body.active
        else "security.emergency_stop.deactivate",
        actor_user_id=ctx.user_id, entity="emergency_stop",
        entity_id=ctx.org_id, detail={"reason": body.reason},
    )
    from app.modules.notifications import notify

    await notify(
        db, organization_id=ctx.org_id, kind="security",
        title=("🛑 EMERGENCY STOP activated" if body.active
               else "✅ Emergency stop lifted"),
        body=(body.reason or "") if body.active else
        "Normal operations may resume after review.",
        link="/dashboard/security")
    await db.commit()
    return {"active": stop.active}


class AgentStopIn(BaseModel):
    reason: str = Field(default="", max_length=500)


@router.post("/emergency-stop/agent")
async def agent_emergency_stop(
    request: Request, body: AgentStopIn, db: DbSession
) -> dict:
    """Paired desktop/voice client (agent token) — ACTIVATE only.

    Spec §19: emergency stop must not depend on the AI model and must be
    reachable from a reliable keyboard shortcut. Deactivation deliberately
    requires an authenticated human via POST /agents/emergency-stop —
    the hotkey can lock the system but never unlock it.
    """
    from app.core.errors import Unauthorized

    org_id, err = _desktop_org_from_request(request, db)
    if not org_id:
        raise Unauthorized(err or "invalid agent token")
    stop = await db.get(EmergencyStop, org_id)
    if not stop:
        stop = EmergencyStop(organization_id=org_id, active=False)
        db.add(stop)
    stop.active = True
    stop.activated_by = "desktop-agent"
    stop.activated_at = datetime.now(timezone.utc)
    stop.reason = (body.reason or "desktop hotkey / tray")[:500]
    await record_audit(
        db, organization_id=org_id,
        action="security.emergency_stop.activate",
        actor_user_id=None, actor_label="desktop-agent",
        entity="emergency_stop", entity_id=org_id,
        detail={"via": "agent_token", "reason": stop.reason},
    )
    from app.modules.notifications import notify

    await notify(
        db, organization_id=org_id, kind="security",
        title="🛑 EMERGENCY STOP activated (desktop hotkey)",
        body=stop.reason,
        link="/dashboard/security")
    await db.commit()
    return {
        "active": True,
        "note": "Lock laga.uthane ke liye dashboard (Security) se "
                "authenticated user approval dein — hotkey sirf lock "
                "karta hai, unlock nahi.",
    }


# ------------------------------------------- task graphs (spec §10/§11)
class GraphNodeIn(BaseModel):
    id: str = Field(min_length=1, max_length=50,
                    pattern=r"^[a-z0-9][a-z0-9_-]{0,49}$")
    title: str = Field(default="", max_length=200)
    agent: str = Field(min_length=1, max_length=50)
    goal: str = Field(min_length=3, max_length=4000)
    depends_on: list[str] = Field(default_factory=list, max_length=20)
    input: dict[str, Any] = Field(default_factory=dict)
    timeout_s: float = Field(default=120.0, ge=5.0, le=600.0)
    retries: int = Field(default=1, ge=0, le=3)
    risk: str = Field(default="safe", pattern=r"^(safe|sensitive)$")


class GraphIn(BaseModel):
    goal: str = Field(min_length=3, max_length=4000)
    nodes: list[GraphNodeIn] = Field(min_length=1, max_length=50)


def _graph_dump(row: TaskGraphRun, detail: bool = False) -> dict:
    out: dict[str, Any] = {
        "id": row.id, "goal": row.goal, "status": row.status,
        "progress": row.progress,
        "nodes_count": len(json.loads(row.nodes or "[]")),
        "created_at": (row.created_at.isoformat()
                       if row.created_at else None),
        "finished_at": (row.finished_at.isoformat()
                        if row.finished_at else None),
    }
    if detail:
        out.update({
            "nodes": json.loads(row.nodes or "[]"),
            "results": json.loads(row.results or "{}"),
            "messages": json.loads(row.messages or "[]"),
        })
    return out


@router.post("/graphs", status_code=201)
async def start_graph(body: GraphIn, ctx: ManageDep, db: DbSession) -> dict:
    """Dependency-aware agent graph (spec §10) — validate → background me
    execute. Parallel independent levels, per-node timeout/retry,
    honest per-node outcomes. UI kabhi block nahi hota."""
    from app.modules.agents import taskgraph

    raw = [n.model_dump() for n in body.nodes]
    nodes = taskgraph.parse_graph(raw)  # honest 422 (cycle/unknown/schema)
    run_id = str(uuid.uuid4())
    db.add(TaskGraphRun(
        id=run_id, organization_id=ctx.org_id, goal=body.goal,
        status="running", nodes=json.dumps(raw, ensure_ascii=False),
        results="{}", messages="[]", progress=0, created_by=ctx.user_id,
    ))
    await record_audit(
        db, organization_id=ctx.org_id, action="agent.graph_run",
        actor_user_id=ctx.user_id, entity="task_graph_run",
        entity_id=run_id, detail={"goal": body.goal[:200],
                                  "nodes": len(raw)},
    )
    await db.commit()
    # Commit ke baad hi task start — warna row visibility race.
    asyncio.create_task(taskgraph.execute_graph(
        run_id, nodes=nodes, org_id=ctx.org_id, user_id=ctx.user_id,
        role=ctx.role, locale=ctx.user.locale))
    return {"run_id": run_id, "status": "running", "nodes": len(raw)}


@router.get("/graphs")
async def list_graphs(
    ctx: ManageDep, db: DbSession,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[dict]:
    rows = (await db.scalars(
        select(TaskGraphRun)
        .where(TaskGraphRun.organization_id == ctx.org_id)
        .order_by(TaskGraphRun.created_at.desc())
        .limit(limit))).all()
    return [_graph_dump(r) for r in rows]


@router.get("/graphs/{run_id}")
async def get_graph(run_id: str, ctx: ManageDep, db: DbSession) -> dict:
    row = await db.get(TaskGraphRun, run_id)
    if row is None or row.organization_id != ctx.org_id:
        raise NotFound("Task graph run nahi mila.")
    return _graph_dump(row, detail=True)


@router.post("/graphs/{run_id}/cancel")
async def cancel_graph(run_id: str, ctx: ManageDep, db: DbSession) -> dict:
    """Cancel: live executor ko signal, warna stale row (server restart
    ke baad) honestly finalize karo."""
    from app.modules.agents import taskgraph

    row = await db.get(TaskGraphRun, run_id)
    if row is None or row.organization_id != ctx.org_id:
        raise NotFound("Task graph run nahi mila.")
    if row.status != "running":
        raise Conflict(f"Run pehle se '{row.status}' hai — cancel nahi "
                       "ho sakta.")
    if taskgraph.request_cancel(run_id):
        return {"status": "cancelling",
                "note": "Executor ko signal mil gaya — baaki nodes "
                        "cancel honge."}
    row.status = "cancelled"
    row.finished_at = datetime.now(timezone.utc)
    await record_audit(
        db, organization_id=ctx.org_id, action="agent.graph_cancel",
        actor_user_id=ctx.user_id, entity="task_graph_run",
        entity_id=run_id, detail={"stale": True},
    )
    await db.commit()
    return {"status": "cancelled",
            "note": "Koi live executor nahi mila (server restart?) — run "
                    "marked cancelled."}
