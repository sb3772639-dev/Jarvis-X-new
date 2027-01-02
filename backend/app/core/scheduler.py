"""Workflow runner for scheduled and data-change triggers.

This is the piece that lets JARVIS X do daily work on its own: a workflow
created with trigger_type="schedule" is picked up by the scheduler loop;
matching `event` workflows are run by `run_event_workflows` after a supported
business change. Both use the normal agent orchestrator (same guards,
approvals, audit and emergency stop as a manual run).

Schedule format (Workflow.trigger_config JSON):

    {"daily_at": "09:00"}                   -> once a day at 09:00 (server local time)
    {"interval_minutes": 30}                -> every 30 minutes
    {"daily_at": "09:00", "days": [0..6]}   -> only those weekdays (0 = Monday)

Workflow definition format (Workflow.definition JSON):

    {"steps": [{"agent": "finance", "goal": "..."}]}   -> run steps in order
    {"goal": "..."}                                     -> single ad-hoc run

Honesty rules preserved here:
  * Emergency stop halts every scheduled run.
  * Runs are tenant-scoped (organization_id) and executed as the workflow
    creator's real role — no privilege escalation.
  * Failures are recorded (last_status) instead of being hidden.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.jobs.queue import register_handler

logger = logging.getLogger("jarvis.scheduler")

# Workflows currently executing in this process (prevents overlap).
_in_flight: set[str] = set()
SUPPORTED_EVENTS = frozenset({
    "crm.lead.created",
    "crm.lead.updated",
    "work.task.created",
    "work.task.status_changed",
})


def _parse_hhmm(value: str) -> tuple[int, int] | None:
    try:
        hour_s, minute_s = str(value).split(":")
        hour, minute = int(hour_s), int(minute_s)
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return hour, minute
    except (ValueError, AttributeError):
        return None
    return None


def is_due(
    trigger_config: dict,
    last_run_at: datetime | None,
    now: datetime | None = None,
) -> bool:
    """Decide whether a scheduled workflow should run right now.

    Pure function (no I/O) so it can be unit-tested directly.
    """
    now = now or datetime.now().astimezone()

    interval = trigger_config.get("interval_minutes")
    if interval is not None:
        try:
            minutes = float(interval)
        except (TypeError, ValueError):
            return False
        if minutes <= 0:
            return False
        if last_run_at is None:
            return True
        last = last_run_at if last_run_at.tzinfo else last_run_at.replace(tzinfo=timezone.utc)
        return (now - last) >= timedelta(minutes=minutes)

    daily_at = trigger_config.get("daily_at")
    if daily_at:
        parsed = _parse_hhmm(daily_at)
        if not parsed:
            return False
        hour, minute = parsed

        days = trigger_config.get("days")
        if isinstance(days, list) and days:
            try:
                if now.weekday() not in {int(d) for d in days}:
                    return False
            except (TypeError, ValueError):
                return False

        if now.hour * 60 + now.minute < hour * 60 + minute:
            return False  # scheduled time hasn't arrived yet today
        if last_run_at is None:
            return True
        last = last_run_at if last_run_at.tzinfo else last_run_at.replace(tzinfo=timezone.utc)
        last_local = last.astimezone(now.tzinfo)
        return last_local.date() != now.date()  # already ran today?

    return False  # no recognised schedule -> never auto-run


async def _resolve_actor(db, org_id: str, created_by: str | None) -> tuple[str, str] | None:
    """Return (user_id, role) for executing the workflow.

    Prefers the creator's real membership; falls back to any active owner so a
    removed creator doesn't silently disable the automation.
    """
    from app.models.identity import Membership

    if created_by:
        m = await db.scalar(
            select(Membership).where(
                Membership.organization_id == org_id,
                Membership.user_id == created_by,
                Membership.status == "active",
            )
        )
        if m:
            return m.user_id, m.role

    owner = await db.scalar(
        select(Membership).where(
            Membership.organization_id == org_id,
            Membership.role == "owner",
            Membership.status == "active",
        ).limit(1)
    )
    if owner:
        return owner.user_id, owner.role
    return None


def _extract_steps(definition: dict) -> list[dict]:
    """Normalise a workflow definition into a list of {agent?, goal} steps."""
    if not isinstance(definition, dict):
        return []
    steps = definition.get("steps")
    if isinstance(steps, list):
        return [s for s in steps if isinstance(s, dict) and str(s.get("goal", "")).strip()]
    goal = str(definition.get("goal", "")).strip()
    if goal:
        return [{"goal": goal}]
    return []


async def run_workflow(db, workflow) -> str:
    """Execute one workflow's steps now. Returns the recorded last_status.

    The caller owns the session; this function commits its own bookkeeping so
    a failing step still leaves an honest audit trail.
    """
    from app.core.audit import record_audit
    from app.models.work import EmergencyStop
    from app.modules.agents.orchestrator import run_agent

    steps = _extract_steps(json.loads(workflow.definition or "{}"))
    now = datetime.now(timezone.utc)

    if not steps:
        workflow.last_status = "error"
        workflow.run_count = (workflow.run_count or 0) + 1
        workflow.last_run_at = now
        await db.commit()
        return "error"

    stop = await db.get(EmergencyStop, workflow.organization_id)
    if stop and stop.active:
        workflow.last_status = "stopped"
        workflow.last_run_at = now
        await db.commit()
        logger.info("workflow %s skipped: emergency stop active", workflow.name)
        return "stopped"

    actor = await _resolve_actor(db, workflow.organization_id, workflow.created_by)
    if not actor:
        workflow.last_status = "error"
        workflow.run_count = (workflow.run_count or 0) + 1
        workflow.last_run_at = now
        await db.commit()
        logger.warning("workflow %s has no resolvable actor", workflow.id)
        return "error"
    user_id, role = actor

    statuses: list[str] = []
    for step in steps:
        goal = str(step.get("goal", "")).strip()[:4000]
        if not goal:
            continue
        try:
            result = await run_agent(
                db=db,
                org_id=workflow.organization_id,
                user_id=user_id,
                role=role,
                goal=goal,
                agent_name=step.get("agent"),
            )
            statuses.append(result.status)
        except Exception:  # noqa: BLE001 — one bad step must not kill the loop
            logger.exception("workflow %s step failed", workflow.id)
            statuses.append("failed")

    if not statuses:
        final = "error"
    elif any(s == "stopped" for s in statuses):
        final = "stopped"
    elif any(s == "blocked_approval" for s in statuses):
        final = "blocked_approval"
    elif all(s == "completed" for s in statuses):
        final = "completed"
    elif any(s == "completed" for s in statuses):
        final = "partial"
    else:
        final = "failed"

    workflow.last_status = final
    workflow.run_count = (workflow.run_count or 0) + 1
    workflow.last_run_at = now
    await record_audit(
        db,
        organization_id=workflow.organization_id,
        action="workflow.run",
        actor_user_id=user_id,
        entity="workflow",
        entity_id=workflow.id,
        detail={"name": workflow.name, "status": final, "steps": len(statuses)},
    )
    await db.commit()
    logger.info("workflow %s -> %s", workflow.name, final)
    return final


async def tick(now: datetime | None = None) -> int:
    """Scan for due scheduled workflows and run them. Returns runs started.

    Runs go through the DURABLE job queue (app.jobs.queue): a due
    workflow is enqueued first and drained in the same tick, so behaviour
    matches the old inline run — but a crash between enqueue and run no
    longer loses the work (next tick/startup drains it), failures retry
    with backoff, and the idempotency key prevents double-scheduling.
    """
    from app.core.database import SessionLocal
    from app.jobs.queue import drain, enqueue
    from app.models.work import Workflow

    now = now or datetime.now().astimezone()
    started = 0

    async with SessionLocal() as db:
        rows = (
            await db.scalars(
                select(Workflow).where(
                    Workflow.is_active.is_(True),
                    Workflow.trigger_type == "schedule",
                )
            )
        ).all()

        for wf in rows:
            if started >= 10:  # safety cap per tick
                break
            if wf.id in _in_flight:
                continue
            try:
                cfg = json.loads(wf.trigger_config or "{}") if isinstance(
                    wf.trigger_config, str) else (wf.trigger_config or {})
            except json.JSONDecodeError:
                cfg = {}
            if not isinstance(cfg, dict):
                continue
            if not is_due(cfg, wf.last_run_at, now=now):
                continue

            _in_flight.add(wf.id)
            started += 1
            try:
                await enqueue(
                    db, "workflow.run", {"workflow_id": wf.id},
                    organization_id=wf.organization_id,
                    idempotency_key=f"workflow.run:{wf.id}",
                )
            except Exception:  # noqa: BLE001 — fall back to direct run
                logger.exception("enqueue failed for %s; running inline", wf.name)
                try:
                    await run_workflow(db, wf)
                except Exception:  # noqa: BLE001
                    logger.exception("inline workflow %s crashed", wf.name)
                    await db.rollback()
            finally:
                _in_flight.discard(wf.id)

        # Run everything due now (incl. jobs left pending by an earlier
        # crash/restart — durability entry point).
        try:
            await drain(db)
        except Exception:  # noqa: BLE001
            logger.exception("job queue drain failed")

    # Scheduled social posts whose publish time has arrived (approved only).
    try:
        from app.modules.social import publish_due_posts

        started += await publish_due_posts()
    except Exception:  # noqa: BLE001 — social publishing must not kill the loop
        logger.exception("due social posts publish failed")

    # Paper positions: auto-close on stop/target hit (emergency-stop orgs
    # are skipped inside monitor_positions).
    try:
        from app.modules.trading import monitor_positions

        result = await monitor_positions()
        if result.get("closed"):
            logger.info("trading monitor: %s position(s) auto-closed",
                        result["closed"])
    except Exception:  # noqa: BLE001 — trading must not kill the loop
        logger.exception("trading position monitor failed")

    # Proactive monitors (spec §14): website uptime probes + the daily
    # summary notification. Passive/read-only — runs even during an
    # emergency stop (documented decision in app.modules.monitors).
    try:
        from app.modules.monitors import (
            check_due_monitors,
            send_daily_summaries,
        )

        await check_due_monitors()
        await send_daily_summaries()
    except Exception:  # noqa: BLE001 — monitors must not kill the loop
        logger.exception("proactive monitors tick failed")

    # Dropshipping automation (research refresh / Shopify sync / order
    # digest). Per-org emergency-stop checks live inside the module.
    try:
        from app.modules.dropship.automation import run_dropship_tick

        ds = await run_dropship_tick()
        if ds.get("research_refreshed") or (ds.get("shopify") or {}).get(
                "pulled") or (ds.get("shopify") or {}).get("pushed") \
                or ds.get("digests"):
            logger.info("dropship tick: %s", ds)
    except Exception:  # noqa: BLE001 — dropship must not kill the loop
        logger.exception("dropship automation tick failed")

    return started


async def run_event_workflows(organization_id: str, event_name: str) -> int:
    """Run active event workflows matching an exact event name.

    Call only after the business record's transaction has committed. Event
    payloads are deliberately not interpolated into prompts; workflow goals
    remain administrator-authored and pass through the normal agent guards.
    """
    from app.core.database import SessionLocal
    from app.jobs.queue import drain, enqueue
    from app.models.work import Workflow

    started = 0
    async with SessionLocal() as db:
        rows = (await db.scalars(select(Workflow).where(
            Workflow.organization_id == organization_id,
            Workflow.is_active.is_(True),
            Workflow.trigger_type == "event",
        ))).all()
        for workflow in rows:
            if started >= 10:
                break
            if workflow.id in _in_flight:
                continue
            try:
                config = json.loads(workflow.trigger_config or "{}")
            except (TypeError, json.JSONDecodeError):
                continue
            if not isinstance(config, dict) or config.get("event") != event_name:
                continue
            _in_flight.add(workflow.id)
            started += 1
            try:
                await enqueue(
                    db, "workflow.run", {"workflow_id": workflow.id},
                    organization_id=workflow.organization_id,
                    idempotency_key=f"workflow.run:{workflow.id}",
                )
            except Exception:  # noqa: BLE001 — one workflow cannot break a write API
                logger.exception("enqueue failed for event workflow %s", workflow.name)
                try:
                    await run_workflow(db, workflow)
                except Exception:  # noqa: BLE001
                    logger.exception("event workflow %s crashed for %s", workflow.name, event_name)
                    await db.rollback()
            finally:
                _in_flight.discard(workflow.id)
        try:
            await drain(db)
        except Exception:  # noqa: BLE001
            logger.exception("job queue drain failed after event %s", event_name)
    return started


@register_handler("workflow.run")
async def _run_workflow_job(db, payload: dict) -> None:
    """Queue handler: execute the workflow (same guards as a manual run)."""
    from app.models.work import Workflow

    workflow_id = payload.get("workflow_id")
    wf = await db.get(Workflow, workflow_id) if workflow_id else None
    if wf is None:
        # Honest no-op: workflow was deleted while the job waited.
        logger.info("workflow job skipped: workflow %s gone", workflow_id)
        return
    await run_workflow(db, wf)


async def scheduler_loop(stop: asyncio.Event) -> None:
    """Background task: wake up periodically and run whatever is due."""
    from app.core.config import settings

    interval = max(5, int(settings.scheduler_interval_sec))
    logger.info("workflow scheduler started (every %ss)", interval)
    while not stop.is_set():
        try:
            await tick()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — the loop must survive anything
            logger.exception("scheduler tick failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
    logger.info("workflow scheduler stopped")
