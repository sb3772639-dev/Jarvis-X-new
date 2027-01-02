"""Video automation API — generate AI videos, download, YouTube upload."""
from __future__ import annotations

import asyncio
import logging
import uuid
import urllib.parse
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.models.video import VideoJob
from app.modules.video import pipeline, youtube

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/video", tags=["video"])

CreateDep = Annotated[CurrentUser, Depends(require_permission("video.create"))]
UploadDep = Annotated[CurrentUser, Depends(require_permission("video.upload"))]

LANGUAGES = ("en", "roman_ur", "ur")

# keep strong refs so background tasks are not garbage-collected
_TASKS: set[asyncio.Task] = set()


def _job_dict(j: VideoJob) -> dict:
    return {
        "id": j.id, "topic": j.topic, "language": j.language,
        "status": j.status, "stage": j.stage, "progress": j.progress,
        "title": j.title, "description": j.description,
        "hashtags": j.hashtags or [], "voice": j.voice,
        "youtube_id": j.youtube_id, "youtube_url": j.youtube_url,
        "error": j.error,
        "has_video": bool(j.video_path),
        "created_at": j.created_at.isoformat() if j.created_at else None,
        "finished_at": j.finished_at.isoformat() if j.finished_at else None,
    }


class CreateJobIn(BaseModel):
    topic: str = Field(min_length=3, max_length=1000)
    language: str = Field(default="en")


def _videos_root() -> Path:
    base = Path(__file__).resolve().parents[3]  # backend/
    return base / "data" / "videos"


def _safe_file(path_str: str | None, suffix: str) -> Path:
    """Resolve a stored path and make sure it lives under data/videos/."""
    if not path_str:
        raise NotFound("File not ready yet.")
    p = Path(path_str).resolve()
    root = _videos_root().resolve()
    if not str(p).startswith(str(root)) or p.suffix.lower() != suffix:
        raise NotFound("File not found.")
    if not p.exists():
        raise NotFound("File missing on disk.")
    return p


@router.post("/jobs", status_code=201)
async def create_job(
    ctx: CreateDep, db: DbSession, body: CreateJobIn,
) -> dict:
    language = body.language if body.language in LANGUAGES else "en"
    topic = body.topic.strip()
    if len(topic) < 3:
        raise ValidationFailed("Topic kam se kam 3 characters ka hona chahiye.")

    job = VideoJob(
        id=str(uuid.uuid4()), organization_id=ctx.org_id, created_by=ctx.user_id,
        topic=topic, language=language, status="queued",
        stage="Queue mein hai", progress=0,
    )
    db.add(job)
    await record_audit(
        db, organization_id=ctx.org_id, action="video.create",
        actor_user_id=ctx.user_id, entity="video_job",
        detail={"topic": topic[:200], "language": language},
    )
    await db.commit()

    task = asyncio.create_task(pipeline.run_job(
        job.id, ctx.org_id, ctx.user_id, topic, language,
    ))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)

    return _job_dict(job)


@router.get("/jobs")
async def list_jobs(ctx: CreateDep, db: DbSession) -> list[dict]:
    rows = (await db.scalars(
        select(VideoJob).where(VideoJob.organization_id == ctx.org_id)
        .order_by(VideoJob.created_at.desc()).limit(100)
    )).all()
    return [_job_dict(j) for j in rows]


@router.get("/jobs/{job_id}")
async def get_job(ctx: CreateDep, db: DbSession, job_id: str) -> dict:
    job = await db.scalar(select(VideoJob).where(
        VideoJob.id == job_id, VideoJob.organization_id == ctx.org_id,
    ))
    if job is None:
        raise NotFound("Video job not found.")
    return _job_dict(job)


@router.get("/jobs/{job_id}/file")
async def download_file(
    ctx: CreateDep, db: DbSession, job_id: str,
    kind: str = Query(default="video"),
) -> FileResponse:
    job = await db.scalar(select(VideoJob).where(
        VideoJob.id == job_id, VideoJob.organization_id == ctx.org_id,
    ))
    if job is None:
        raise NotFound("Video job not found.")
    spec = {
        "video": (job.video_path, ".mp4", "video/mp4"),
        "srt": (job.srt_path, ".srt", "text/plain"),
        "meta": (job.meta_path, ".txt", "text/plain"),
    }.get(kind)
    if spec is None:
        raise NotFound("Unknown file kind.")
    path, suffix, mime = spec
    p = _safe_file(path, suffix)
    return FileResponse(p, media_type=mime, filename=p.name)


@router.post("/jobs/{job_id}/youtube")
async def upload_to_youtube(ctx: UploadDep, db: DbSession, job_id: str) -> dict:
    job = await db.scalar(select(VideoJob).where(
        VideoJob.id == job_id, VideoJob.organization_id == ctx.org_id,
    ))
    if job is None:
        raise NotFound("Video job not found.")
    if job.status != "ready" or not job.video_path:
        raise ValidationFailed("Video abhi ready nahi hai.")
    if job.youtube_id:
        return {"youtube_id": job.youtube_id, "youtube_url": job.youtube_url}

    p = _safe_file(job.video_path, ".mp4")
    tags = [f"#{h}" for h in (job.hashtags or [])]
    video_id, url = await youtube.upload(
        db, ctx.org_id, p, job.title or job.topic,
        job.description or job.topic, tags,
    )
    job.youtube_id = video_id
    job.youtube_url = url
    await record_audit(
        db, organization_id=ctx.org_id, action="video.youtube_upload",
        actor_user_id=ctx.user_id, entity="video_job",
        detail={"job_id": job_id, "youtube_id": video_id},
    )
    await db.commit()
    return {"youtube_id": video_id, "youtube_url": url}


@router.get("/youtube/status")
async def youtube_status(ctx: CreateDep, db: DbSession) -> dict:
    return await youtube.status(db, ctx.org_id)


@router.get("/youtube/auth")
async def youtube_auth(ctx: CreateDep, db: DbSession) -> dict:
    url = await youtube.start_auth(db, ctx.org_id)
    from app.core.config import settings
    return {"url": url, "redirect_uri": settings.youtube_redirect_uri}


@router.get("/youtube/callback")
async def youtube_callback(
    db: DbSession, code: str | None = None, state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """Google redirects here; verify state, store tokens, send the user back."""
    frontend = "http://localhost:3000/dashboard/youtube"
    if error or not code or not state:
        return RedirectResponse(f"{frontend}?yt=error&reason={error or 'no_code'}")
    # state is "<org_id>.<random>" — org half locates the connection,
    # youtube.finish_auth verifies the whole value against what we stored.
    org_id = state.split(".", 1)[0]
    try:
        await youtube.finish_auth(db, org_id, state, code)
        return RedirectResponse(f"{frontend}?yt=connected")
    except Exception as exc:  # noqa: BLE001 — show the reason in the UI
        logger.warning("youtube callback failed: %s", exc)
        return RedirectResponse(
            f"{frontend}?yt=error&reason={urllib.parse.quote(str(exc)[:200])}"
        )
