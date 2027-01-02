"""Durable job queue engine: enqueue → claim → run → complete/fail.

Why this exists (spec: "durable queue / worker"):
  * Pending jobs are DB rows — a process restart does NOT lose them.
  * Failures retry with exponential backoff up to `max_attempts`, then go
    `dead` with `last_error` kept (honest: never silently dropped).
  * `idempotency_key` dedupes against ACTIVE rows only, so a crash between
    enqueue and run can never double-schedule the same work window, while
    a later window may legitimately enqueue again.
  * Stale `running` locks (crashed process) are recovered to `pending` on
    every drain.

Honest limits (documented, not hidden): the worker is in-process (the
scheduler loop drains it) — single machine, no distributed workers, at
least-once execution semantics. Handlers run with the same guards,
approvals and emergency-stop checks as manual runs (handlers call the
normal execution paths).
"""
from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.queue import JobQueue

logger = logging.getLogger("jarvis.jobs")

_BACKOFF_BASE_SEC = 30          # 30s, 60s, 120s ... exponential
_STALE_LOCK_SEC = 600           # running longer than this = crashed process

Handler = Callable[[AsyncSession, dict], Awaitable[None]]
_HANDLERS: dict[str, Handler] = {}


def register_handler(kind: str, fn: Handler | None = None):
    """Register the handler for a job kind.

    Usable as `register_handler(kind, fn)` or as a decorator
    `@register_handler(kind)`.
    """
    if fn is not None:
        _HANDLERS[kind] = fn
        return fn

    def deco(f: Handler) -> Handler:
        _HANDLERS[kind] = f
        return f
    return deco


def handler_for(kind: str) -> Handler | None:
    return _HANDLERS.get(kind)


async def enqueue(
    db: AsyncSession,
    kind: str,
    payload: dict,
    *,
    organization_id: str | None = None,
    idempotency_key: str | None = None,
    run_at: datetime | None = None,
    max_attempts: int = 3,
) -> JobQueue:
    """Persist a job. Commits immediately (durability is the point).

    If an ACTIVE (pending/running) job with the same idempotency key
    exists, that row is returned instead of creating a duplicate.
    """
    if idempotency_key:
        existing = await db.scalar(
            select(JobQueue).where(
                JobQueue.idempotency_key == idempotency_key,
                JobQueue.status.in_(("pending", "running")),
            )
        )
        if existing:
            return existing

    job = JobQueue(
        id=str(uuid.uuid4()),
        organization_id=organization_id,
        kind=kind,
        payload=payload or {},
        idempotency_key=idempotency_key,
        status="pending",
        attempts=0,
        max_attempts=max(1, max_attempts),
        run_at=run_at or datetime.now(timezone.utc),
    )
    db.add(job)
    await db.commit()
    logger.info("job enqueued kind=%s id=%s", kind, job.id)
    return job


async def claim(db: AsyncSession, *, kind: str | None = None,
                now: datetime | None = None) -> JobQueue | None:
    """Atomically take the oldest due pending job (optimistic lock).

    `UPDATE ... WHERE status='pending'` rowcount decides the winner, so
    two concurrent drains can never claim the same row.
    """
    now = now or datetime.now(timezone.utc)
    stmt = (
        select(JobQueue)
        .where(
            JobQueue.status == "pending",
            JobQueue.run_at <= now,
            JobQueue.attempts < JobQueue.max_attempts,
        )
        .order_by(JobQueue.run_at)
        .limit(1)
    )
    if kind:
        stmt = stmt.where(JobQueue.kind == kind)
    job = await db.scalar(stmt)
    if job is None:
        return None
    result = await db.execute(
        update(JobQueue)
        .where(JobQueue.id == job.id, JobQueue.status == "pending")
        .values(status="running", locked_at=now, attempts=job.attempts + 1)
    )
    if result.rowcount != 1:
        await db.rollback()
        return None  # lost the race — someone else claimed it
    await db.commit()
    await db.refresh(job)
    return job


async def complete(db: AsyncSession, job: JobQueue) -> None:
    job.status = "done"
    job.locked_at = None
    job.last_error = None
    await db.commit()


async def fail(db: AsyncSession, job: JobQueue, error: str,
               *, now: datetime | None = None) -> None:
    """Record an honest failure: retry with backoff, or `dead`."""
    now = now or datetime.now(timezone.utc)
    job.last_error = str(error)[:2000]
    if job.attempts >= job.max_attempts:
        job.status = "dead"
        job.locked_at = None
        logger.warning("job dead kind=%s id=%s attempts=%s error=%s",
                       job.kind, job.id, job.attempts, job.last_error)
    else:
        backoff = _BACKOFF_BASE_SEC * (2 ** (job.attempts - 1))
        job.status = "pending"
        job.locked_at = None
        job.run_at = now + timedelta(seconds=backoff)
        logger.warning("job retry kind=%s id=%s attempt=%s/%s in %ss error=%s",
                       job.kind, job.id, job.attempts, job.max_attempts,
                       backoff, job.last_error)
    await db.commit()


async def recover_stale(db: AsyncSession, *, now: datetime | None = None,
                        older_than_sec: int = _STALE_LOCK_SEC) -> int:
    """Return crashed 'running' jobs (stale lock) to pending."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=older_than_sec)
    result = await db.execute(
        update(JobQueue)
        .where(JobQueue.status == "running", JobQueue.locked_at < cutoff)
        .values(
            status="pending",
            locked_at=None,
            last_error="recovered from stale lock (process restart?)",
        )
    )
    await db.commit()
    if result.rowcount:
        logger.info("recovered %s stale job(s)", result.rowcount)
    return result.rowcount


async def drain(db: AsyncSession, *, limit: int = 10,
                now: datetime | None = None) -> int:
    """Recover stale locks, then run every due job. Returns jobs processed."""
    await recover_stale(db, now=now)
    processed = 0
    for _ in range(limit):
        job = await claim(db, now=now)
        if job is None:
            break
        handler = _HANDLERS.get(job.kind)
        try:
            if handler is None:
                raise RuntimeError(
                    f"no handler registered for job kind {job.kind!r}"
                )
            await handler(db, job.payload or {})
            await complete(db, job)
        except Exception as exc:  # noqa: BLE001 — one bad job must not kill the loop
            logger.exception("job failed kind=%s id=%s", job.kind, job.id)
            await fail(db, job, exc)
        processed += 1
    return processed
