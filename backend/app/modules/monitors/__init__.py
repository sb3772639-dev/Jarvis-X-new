"""Proactive monitors (spec §14) — website uptime + daily summary.

Design rules (honesty preserved):
- Probes are read-only HTTP GETs. `up` means a response actually
  arrived; a connection failure is `down` with the real error — never a
  fabricated healthy status. 5xx counts as down (reachable but broken).
- Uptime notifications fire only on STATE CHANGE (down / recovered), so
  one outage cannot spam the notification feed.
- The daily summary counts come straight from the DB (due/overdue
  tasks, pending approvals, new leads, sites down) — no invented metrics.
- Emergency stop does NOT disable monitoring: probing and summarising
  are passive observation (read-only), not actions on the system.
  Documented decision — workflow/agent runs remain halted by e-stop.
- The summary is sent exactly once per org per day (daily_summary_logs
  composite PK), after settings.daily_summary_hour local time.
"""
from __future__ import annotations

import logging
import time as _time
import uuid
from datetime import datetime, time as dtime, timedelta, timezone
from urllib.parse import urlparse

import httpx
from sqlalchemy import delete, func, select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.monitors import DailySummaryLog, SiteMonitor, SiteMonitorCheck

logger = logging.getLogger("jarvis.monitors")

PROBE_TIMEOUT = 10.0
CHECK_RETENTION_DAYS = 7
MAX_PROBES_PER_TICK = 20


def _aware(dt: datetime) -> datetime:
    """SQLite may hand back naive datetimes — treat them as UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def probe(url: str) -> dict:
    """One honest HTTP GET -> {status, http_status, latency_ms, error}."""
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return {
            "status": "error",
            "http_status": None,
            "latency_ms": None,
            "error": "sirf http/https URLs monitor ho sakte hain",
        }
    t0 = _time.perf_counter()
    try:
        async with httpx.AsyncClient(
            timeout=PROBE_TIMEOUT, follow_redirects=True,
        ) as client:
            r = await client.get(url)
        ms = int((_time.perf_counter() - t0) * 1000)
        if r.status_code >= 500:
            return {"status": "down", "http_status": r.status_code,
                    "latency_ms": ms,
                    "error": f"HTTP {r.status_code} (server error)"}
        return {"status": "up", "http_status": r.status_code,
                "latency_ms": ms, "error": None}
    except Exception as exc:  # noqa: BLE001 — network reality, reported
        return {"status": "down", "http_status": None, "latency_ms": None,
                "error": f"{type(exc).__name__}: {exc}"[:500]}


async def apply_probe(db, monitor: SiteMonitor, result: dict,
                      now: datetime) -> bool:
    """Write one probe result onto the monitor (+history +change notify).

    Shared by the background loop and the manual "check now" API so both
    behave identically. Does NOT commit — caller owns the transaction.
    Returns True if a state-change notification was queued.
    """
    from app.modules.notifications import notify

    monitor.last_checked_at = now
    monitor.last_status = result["status"]
    monitor.last_http_status = result["http_status"]
    monitor.last_latency_ms = result["latency_ms"]
    monitor.last_error = result["error"]

    prev = monitor.last_notified_status
    monitor.last_notified_status = result["status"]

    db.add(SiteMonitorCheck(
        id=str(uuid.uuid4()),
        monitor_id=monitor.id,
        checked_at=now,
        status=result["status"],
        http_status=result["http_status"],
        latency_ms=result["latency_ms"],
        error=result["error"],
    ))
    # keep history bounded: only this monitor's rows past retention
    await db.execute(delete(SiteMonitorCheck).where(
        SiteMonitorCheck.monitor_id == monitor.id,
        SiteMonitorCheck.checked_at
        < now - timedelta(days=CHECK_RETENTION_DAYS),
    ))

    if prev is None or prev == result["status"]:
        return False  # first check (baseline) or no change — no notify

    down = result["status"] == "down"
    detail = (
        result["error"] or
        f"HTTP {result['http_status']} · {result['latency_ms']}ms"
    )
    await notify(
        db,
        organization_id=monitor.organization_id,
        kind="info",
        title=(f"🔴 DOWN — {monitor.name}" if down
               else f"🟢 RECOVERED — {monitor.name}"),
        body=f"{monitor.url} → {result['status']} · {detail}",
        link="/dashboard/monitors",
    )
    logger.info("monitor %s: %s -> %s", monitor.name, prev,
                result["status"])
    return True


async def check_due_monitors(now: datetime | None = None) -> int:
    """Probe every enabled monitor whose interval elapsed. Returns count."""
    now = now or datetime.now(timezone.utc)
    ran = 0
    async with SessionLocal() as db:
        rows = (await db.scalars(
            select(SiteMonitor).where(SiteMonitor.enabled.is_(True))
        )).all()
        for m in rows:
            if ran >= MAX_PROBES_PER_TICK:
                break
            if m.last_checked_at:
                elapsed = now - _aware(m.last_checked_at)
                if elapsed < timedelta(minutes=max(1, m.interval_minutes or 5)):
                    continue
            try:
                result = await probe(m.url)
                await apply_probe(db, m, result, now)
                await db.commit()
                ran += 1
            except Exception:  # noqa: BLE001 — one bad monitor, no more
                logger.exception("monitor %s probe failed", m.id)
                await db.rollback()
    return ran


async def _summary_counts(db, org_id: str,
                          local: datetime) -> dict[str, int]:
    """Honest DB counts for one org's daily summary."""
    from app.models.crm import Lead
    from app.models.work import Approval, Task

    day_start = datetime.combine(local.date(), dtime.min,
                                 tzinfo=local.tzinfo)
    day_end = day_start + timedelta(days=1)
    yesterday = day_start - timedelta(days=1)
    open_statuses = ("todo", "in_progress", "review", "blocked")

    async def count(model, *conds) -> int:
        stmt = select(func.count()).select_from(model).where(
            model.organization_id == org_id, *conds)
        return int((await db.execute(stmt)).scalar_one())

    return {
        "Due today": await count(
            Task, Task.due_date >= day_start, Task.due_date < day_end,
            Task.status.in_(open_statuses)),
        "Overdue": await count(
            Task, Task.due_date < day_start,
            Task.status.in_(open_statuses)),
        "Pending approvals": await count(
            Approval, Approval.status == "pending"),
        "New leads (24h)": await count(Lead, Lead.created_at >= yesterday),
        "Sites down": await count(
            SiteMonitor, SiteMonitor.last_status == "down"),
    }


async def send_daily_summaries(now: datetime | None = None) -> int:
    """One summary notification per org per day, after the configured
    local hour. Returns how many summaries were sent this tick."""
    local = now.astimezone() if now else datetime.now().astimezone()
    try:
        hour = int(settings.daily_summary_hour)
    except (TypeError, ValueError):
        hour = 9
    if not 0 <= hour <= 23:
        hour = 9
    if local.hour < hour:
        return 0

    day = local.date()
    sent = 0
    async with SessionLocal() as db:
        from app.models.identity import Organization
        from app.modules.notifications import notify

        orgs = list((await db.scalars(
            select(Organization.id)
        )).all())
        for org_id in orgs:
            existing = await db.get(
                DailySummaryLog,
                {"organization_id": org_id, "day": day},
            )
            if existing:
                continue
            try:
                counts = await _summary_counts(db, org_id, local)
                body = " · ".join(f"{k}: {v}" for k, v in counts.items())
                await notify(
                    db,
                    organization_id=org_id,
                    kind="info",
                    title=f"🌅 Daily summary — {day.isoformat()}",
                    body=body,
                    link="/dashboard",
                )
                db.add(DailySummaryLog(
                    organization_id=org_id, day=day,
                    sent_at=datetime.now(timezone.utc),
                ))
                await db.commit()
                sent += 1
                logger.info("daily summary sent for org %s", org_id)
            except Exception:  # noqa: BLE001 — one org must not block rest
                logger.exception("daily summary failed for org %s", org_id)
                await db.rollback()
    return sent
