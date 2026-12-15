"""Job tracker API — LinkedIn & Jobs department (spec Part 10).

Endpoints:
- GET    /jobs             list org-scoped tracked jobs (+ status catalog)
- POST   /jobs             save a job (manual / pasted / url)
- PATCH  /jobs/{id}        update status, notes, details
- DELETE /jobs/{id}        remove a tracked job
- POST   /jobs/{id}/score  AI CV-vs-job match (0-100 + honest notes)

Permissions: reads need `task.view`; writes need task.create/edit/delete
(a tracker row is a personal, task-like record — no new permission keys).
The score endpoint needs `ai.chat` because it makes a real AI call.

Honesty rules:
- No auto-search / auto-apply here (LinkedIn has no free official API;
  platform automation is BLOCKED and says so in the response).
- match_score is NULL until a real AI scoring call succeeded — never a
  made-up number. The model's own notes are stored verbatim.
"""
from __future__ import annotations

import json
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, CurrentUserDep, DbSession, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.models.jobs import JOB_STATUSES, JobTracker

router = APIRouter(prefix="/jobs", tags=["jobs"])

ViewDep = CurrentUserDep
CreateDep = Annotated[CurrentUser, Depends(require_permission("task.create"))]
EditDep = Annotated[CurrentUser, Depends(require_permission("task.edit"))]
DeleteDep = Annotated[CurrentUser, Depends(require_permission("task.delete"))]
ScoreDep = Annotated[CurrentUser, Depends(require_permission("ai.chat"))]


class JobIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    company: str = Field(default="", max_length=200)
    url: str = Field(default="", max_length=2048)
    location: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=5000)
    source: Literal["manual", "pasted", "url"] = "manual"


class JobPatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    company: str | None = Field(default=None, max_length=200)
    url: str | None = Field(default=None, max_length=2048)
    location: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=5000)
    status: str | None = None


class ScoreIn(BaseModel):
    # The complete job posting text — never invented from the title alone.
    job_text: str = Field(min_length=20, max_length=20000)
    # The user's real skills/CV text (frontend pre-fills their stated
    # profile; the user can edit it — we never fabricate experience).
    profile_text: str = Field(min_length=10, max_length=20000)


def _validate_url(url: str) -> str:
    url = (url or "").strip()
    if url and not url.lower().startswith(("http://", "https://")):
        raise ValidationFailed("Job URL sirf http/https ho sakta hai.")
    return url


async def _get_job(db: DbSession, org_id: str, job_id: str) -> JobTracker:
    job = await db.scalar(
        select(JobTracker).where(
            JobTracker.id == job_id, JobTracker.organization_id == org_id
        )
    )
    if not job:
        raise NotFound("Tracked job")
    return job


@router.get("")
async def list_jobs(
    ctx: ViewDep,
    db: DbSession,
    status: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict:
    q = select(JobTracker).where(JobTracker.organization_id == ctx.org_id)
    if status:
        if status not in JOB_STATUSES:
            raise ValidationFailed(f"Unknown status '{status}'.")
        q = q.where(JobTracker.status == status)
    rows = (
        await db.scalars(q.order_by(JobTracker.updated_at.desc().nulls_last()).limit(limit))
    ).all()
    return {
        "items": [j.to_dict() for j in rows],
        "statuses": list(JOB_STATUSES),
        "auto_search": False,   # honest: LinkedIn API nahi hai
        "auto_apply": False,    # honest: apply kabhi bina approval ke nahi
    }


@router.post("", status_code=201)
async def create_job(body: JobIn, ctx: CreateDep, db: DbSession) -> dict:
    job = JobTracker(
        organization_id=ctx.org_id,
        created_by=ctx.user_id,
        title=body.title.strip(),
        company=body.company.strip(),
        url=_validate_url(body.url),
        location=body.location.strip(),
        notes=body.notes.strip(),
        source=body.source,
    )
    db.add(job)
    await db.flush()
    await record_audit(
        db, organization_id=ctx.org_id, action="job.create",
        actor_user_id=ctx.user_id, entity="job", entity_id=job.id,
        detail={"title": job.title[:100], "company": job.company[:100]},
    )
    await db.commit()
    return job.to_dict()


@router.patch("/{job_id}")
async def update_job(
    job_id: str, body: JobPatch, ctx: EditDep, db: DbSession
) -> dict:
    job = await _get_job(db, ctx.org_id, job_id)
    changes: dict[str, str] = {}
    if body.status is not None:
        if body.status not in JOB_STATUSES:
            raise ValidationFailed(
                f"Unknown status '{body.status}'. Allowed: {', '.join(JOB_STATUSES)}")
        if job.status != body.status:
            changes = {"from": job.status, "to": body.status}
            job.status = body.status
    if body.title is not None:
        job.title = body.title.strip()
    if body.company is not None:
        job.company = body.company.strip()
    if body.url is not None:
        job.url = _validate_url(body.url)
    if body.location is not None:
        job.location = body.location.strip()
    if body.notes is not None:
        job.notes = body.notes.strip()

    await record_audit(
        db, organization_id=ctx.org_id, action="job.update",
        actor_user_id=ctx.user_id, entity="job", entity_id=job.id,
        detail={"status_change": changes or None,
                "title": job.title[:100]},
    )
    await db.commit()
    return job.to_dict()


@router.delete("/{job_id}")
async def delete_job(job_id: str, ctx: DeleteDep, db: DbSession) -> dict:
    job = await _get_job(db, ctx.org_id, job_id)
    await record_audit(
        db, organization_id=ctx.org_id, action="job.delete",
        actor_user_id=ctx.user_id, entity="job", entity_id=job.id,
        detail={"title": job.title[:100]},
    )
    await db.delete(job)
    await db.commit()
    return {"deleted": True, "id": job_id}


_SCORE_PROMPT = """You are a strict, honest job-fit scorer for a developer's
job tracker. Compare the JOB POSTING against the CANDIDATE PROFILE.

Rules:
- Score 0-100 for genuine fit only. Missing core requirements = low score.
- Never invent skills, degrees, or experience that are not in the profile.
- notes: 2-3 short sentences — strongest match points and the biggest gap.
- Reply with ONLY a JSON object: {"score": <int 0-100>, "notes": "<text>"}
"""


@router.post("/{job_id}/score")
async def score_job(
    job_id: str, body: ScoreIn, ctx: ScoreDep, db: DbSession
) -> dict:
    """Real AI CV/job match. Stores the score only on a valid answer."""
    from app.modules.ai.providers import complete_with_fallback

    job = await _get_job(db, ctx.org_id, job_id)

    messages = [
        {"role": "system", "content": _SCORE_PROMPT},
        {"role": "user", "content":
            f"JOB POSTING:\n{body.job_text.strip()}\n\n"
            f"CANDIDATE PROFILE:\n{body.profile_text.strip()}"},
    ]
    result = await complete_with_fallback(messages)

    raw = (result.text or "").strip()
    m = re.search(r"\{.*\}", raw, flags=re.S)
    if not m:
        raise ValidationFailed(
            f"AI scoring returned no usable answer "
            f"(provider={result.provider}). Score save nahi hua.")
    try:
        parsed = json.loads(m.group(0))
        score = int(parsed["score"])
        notes = str(parsed.get("notes", "")).strip()
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        raise ValidationFailed(
            f"AI scoring answer was malformed (provider={result.provider}). "
            "Score save nahi hua.")
    if not 0 <= score <= 100:
        raise ValidationFailed("AI score 0-100 ke bahar tha — save nahi hua.")
    if not notes:
        raise ValidationFailed("AI ne notes nahi diye — save nahi hua.")

    job.match_score = score
    job.match_notes = notes[:2000]
    await record_audit(
        db, organization_id=ctx.org_id, action="job.score",
        actor_user_id=ctx.user_id, entity="job", entity_id=job.id,
        detail={"score": score, "provider": result.provider},
    )
    await db.commit()
    return {
        "id": job.id,
        "match_score": score,
        "match_notes": job.match_notes,
        "provider": result.provider,
        "model": result.model,
    }
