"""Durable job queue — enqueue/dedupe/claim/retry/recovery + API visibility.

The queue is pure DB machinery (no network), so these tests exercise the
real table through real sessions: durability across sessions, honest
retry/backoff, dead-letter with last_error, and stale-lock recovery.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.core.database import SessionLocal
from app.jobs import queue as jq
from app.jobs.queue import (
    claim,
    complete,
    drain,
    enqueue,
    fail,
    recover_stale,
    register_handler,
)
from app.models.queue import JobQueue


@pytest.fixture(autouse=True)
async def _cleanup_jobs(_ready):
    """Start and end each test with a clean queue (test.* rows only).

    Depends on conftest's session-scoped `_ready` (init_db) so pure-DB
    tests — which never request `client` — still get a schema first.
    Without pre-clean, leftover pending rows from earlier tests would be
    claimed instead of the row under test (claim takes the oldest due).
    """
    async with SessionLocal() as db:
        await db.execute(delete(JobQueue).where(JobQueue.kind.like("test.%")))
        await db.commit()
    yield
    async with SessionLocal() as db:
        await db.execute(delete(JobQueue).where(JobQueue.kind.like("test.%")))
        await db.commit()


async def _enqueue(kind="test.echo", payload=None, **kw):
    async with SessionLocal() as db:
        return await enqueue(db, kind, payload or {"x": 1}, **kw)


async def _get(job_id) -> JobQueue | None:
    async with SessionLocal() as db:
        return await db.get(JobQueue, job_id)


# ------------------------------------------------------------------ enqueue
async def test_enqueue_persists_pending_row():
    job = await _enqueue(idempotency_key="k1")
    stored = await _get(job.id)
    assert stored is not None
    assert stored.status == "pending"
    assert stored.attempts == 0
    assert stored.max_attempts == 3
    assert stored.idempotency_key == "k1"


async def test_enqueue_dedupes_active_key_but_allows_rerun_after_done():
    first = await _enqueue(idempotency_key="same-key")
    # active (pending) with the same key -> same row, no duplicate
    again = await _enqueue(idempotency_key="same-key")
    assert again.id == first.id

    # complete it, then a later window MAY enqueue the same key again
    async with SessionLocal() as db:
        job = await db.get(JobQueue, first.id)
        await complete(db, job)
    rerun = await _enqueue(idempotency_key="same-key")
    assert rerun.id != first.id
    assert rerun.status == "pending"


# -------------------------------------------------------------------- claim
async def test_claim_marks_running_and_second_claim_finds_nothing():
    await _enqueue()
    async with SessionLocal() as db:
        job = await claim(db)
        assert job is not None
        assert job.status == "running"
        assert job.attempts == 1
        assert job.locked_at is not None
        # no other due job -> second claim returns None
        assert await claim(db) is None


async def test_claim_skips_future_run_at_and_exhausted_jobs():
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    await _enqueue(run_at=future)                    # not due yet
    async with SessionLocal() as db:
        assert await claim(db) is None

    # an exhausted job (attempts == max) must never be claimed again
    async with SessionLocal() as db:
        job = await enqueue(db, "test.echo", {}, max_attempts=1)
        job.status = "pending"
        job.attempts = 1
        await db.commit()
        assert await claim(db) is None


# ----------------------------------------------------------- retry / dead
async def test_fail_retries_with_backoff_then_goes_dead():
    async with SessionLocal() as db:
        job = await enqueue(db, "test.echo", {}, max_attempts=2)

        # attempt 1 fails -> pending, future run_at (backoff), error kept
        await claim(db)
        await fail(db, job, "boom #1")
        assert job.status == "pending"
        assert job.last_error == "boom #1"
        assert job.run_at > datetime.now(timezone.utc)

        # make it due now, attempt 2 fails -> attempts == max -> dead
        job.run_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        await db.commit()
        await claim(db)
        await fail(db, job, "boom #2")
        assert job.status == "dead"
        assert job.attempts == 2
        assert job.last_error == "boom #2"

    # dead jobs are never claimed
    async with SessionLocal() as db:
        assert await claim(db) is None


async def test_stale_running_lock_is_recovered_to_pending():
    async with SessionLocal() as db:
        job = await enqueue(db, "test.echo", {})
        await claim(db)
        # simulate a crashed process: lock far in the past
        job.locked_at = datetime.now(timezone.utc) - timedelta(hours=1)
        await db.commit()

        recovered = await recover_stale(db)
        assert recovered >= 1
        await db.refresh(job)
        assert job.status == "pending"
        assert "stale lock" in (job.last_error or "")


# ------------------------------------------------------------------ drain
async def test_drain_runs_handler_and_completes():
    ran: list[dict] = []

    async def handler(db, payload):
        ran.append(payload)

    register_handler("test.echo", handler)
    try:
        await _enqueue(payload={"hello": "world"})
        async with SessionLocal() as db:
            processed = await drain(db)
        assert processed >= 1
        assert ran and ran[0]["hello"] == "world"
        # the job we enqueued is done
        rows: list[JobQueue] = []
        async with SessionLocal() as db:
            rows = list((await db.scalars(
                select(JobQueue).where(JobQueue.kind == "test.echo")
            )).all())
        assert rows and all(r.status == "done" for r in rows)
    finally:
        jq._HANDLERS.pop("test.echo", None)


async def test_drain_without_handler_fails_honestly_then_dead():
    # no handler registered for this kind -> honest error, retried, dead
    async with SessionLocal() as db:
        job = await enqueue(db, "test.no_handler", {}, max_attempts=1)
        processed = await drain(db)
        assert processed >= 1
    stored = await _get(job.id)
    assert stored.status == "dead"
    assert "no handler" in (stored.last_error or "")


async def test_drain_survives_a_crashing_handler_and_retries():
    calls = {"n": 0}

    async def flaky(db, payload):
        calls["n"] += 1
        raise RuntimeError("handler exploded")

    register_handler("test.flaky", flaky)
    try:
        async with SessionLocal() as db:
            job = await enqueue(db, "test.flaky", {}, max_attempts=2)
            await drain(db)
        stored = await _get(job.id)
        assert stored.status == "pending"          # attempt 1 -> retry queued
        assert "handler exploded" in stored.last_error

        # second attempt (due now) -> dead at max_attempts
        async with SessionLocal() as db:
            job2 = await db.get(JobQueue, job.id)
            job2.run_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            await db.commit()
            await drain(db)
        stored = await _get(job.id)
        assert stored.status == "dead"
        assert stored.attempts == 2
        assert calls["n"] == 2
    finally:
        jq._HANDLERS.pop("test.flaky", None)


async def test_pending_job_survives_session_restart():
    """Durability: enqueue in one session, drain in a fresh session."""
    job = await _enqueue(kind="test.restart", payload={"across": "sessions"})

    ran: list[dict] = []

    async def handler(db, payload):
        ran.append(payload)

    register_handler("test.restart", handler)
    try:
        async with SessionLocal() as db:          # brand-new session
            await drain(db)
        assert ran and ran[0]["across"] == "sessions"
        stored = await _get(job.id)
        assert stored.status == "done"
    finally:
        jq._HANDLERS.pop("test.restart", None)


# ------------------------------------------------------------------- API
async def test_job_queue_endpoint_shows_counts_and_jobs(client, owner):
    h = owner["headers"]

    # create a workflow to learn this org's id, then enqueue against it
    r = await client.post("/api/v1/work/workflows", headers=h, json={
        "name": "Queue visibility",
        "trigger_type": "manual",
        "trigger_config": {},
        "definition": {"goal": "show company overview"},
    })
    assert r.status_code == 201, r.text
    wf_id = r.json()["id"]
    async with SessionLocal() as db:
        from app.models.work import Workflow

        wf = await db.get(Workflow, wf_id)
        org_id = wf.organization_id
        await enqueue(db, "workflow.run", {"workflow_id": wf_id},
                      organization_id=org_id)

    r = await client.get("/api/v1/work/job-queue", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body["counts"]) == {"pending", "running", "done", "dead"}
    assert body["counts"]["pending"] >= 1
    mine = [j for j in body["jobs"] if j["kind"] == "workflow.run"]
    assert mine and mine[0]["status"] in ("pending", "running", "done")
    assert mine[0]["attempts"] >= 0


async def test_job_queue_endpoint_is_org_scoped(client, owner):
    h = owner["headers"]
    suffix = uuid.uuid4().hex[:8]
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": f"QueueOther {suffix}",
        "email": f"qother-{suffix}@example.com",
        "password": "Str0ng!Passw0rd",
        "full_name": "Other Org",
    })
    other_h = {"Authorization": f"Bearer {r.json()['access_token']}"}

    # learn the other org's REAL id via one of its own records
    r = await client.post("/api/v1/work/workflows", headers=other_h, json={
        "name": "Other org workflow",
        "trigger_type": "manual",
        "trigger_config": {},
        "definition": {"goal": "show company overview"},
    })
    assert r.status_code == 201, r.text
    async with SessionLocal() as db:
        from app.models.work import Workflow

        other_wf = await db.get(Workflow, r.json()["id"])
        other_org = other_wf.organization_id
        await enqueue(db, "test.other_org", {"secret": True},
                      organization_id=None)  # unscoped row: visible to none
        job = await enqueue(db, "test.other_org", {},
                            organization_id=other_org)
        # owner's org never sees either
        r = await client.get("/api/v1/work/job-queue", headers=h)
        assert r.status_code == 200
        ids = {j["id"] for j in r.json()["jobs"]}
        assert job.id not in ids
        # the other org sees its own
        r = await client.get("/api/v1/work/job-queue", headers=other_h)
        assert r.status_code == 200
        ids = {j["id"] for j in r.json()["jobs"]}
        assert job.id in ids


async def test_scheduler_tick_enqueues_and_drains_through_queue(client, owner):
    """End-to-end: a due workflow flows enqueue -> drain -> run_workflow."""
    from app.core.scheduler import tick

    h = owner["headers"]
    r = await client.post("/api/v1/work/workflows", headers=h, json={
        "name": "Durable tick",
        "trigger_type": "schedule",
        "trigger_config": {"interval_minutes": 5},
        "definition": {"goal": "show company overview"},
    })
    wf_id = r.json()["id"]
    r = await client.post(f"/api/v1/work/workflows/{wf_id}/toggle", headers=h)
    assert r.json()["is_active"] is True

    started = await tick()
    assert started >= 1

    # the run went through the queue and finished there
    async with SessionLocal() as db:
        from app.models.work import Workflow

        wf = await db.get(Workflow, wf_id)
        assert wf.run_count == 1
        jobs = list((await db.scalars(
            select(JobQueue).where(
                JobQueue.kind == "workflow.run",
                JobQueue.idempotency_key == f"workflow.run:{wf_id}",
            )
        )).all())
        assert jobs, "tick must enqueue through the durable queue"
        assert jobs[-1].status == "done"
