"""Video pipeline — topic → script → voiceover → slides → MP4 + SRT.

Runs as a background asyncio task; every stage writes progress back to the
VideoJob row so the dashboard can poll live status.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from pathlib import Path

from app.models.video import VideoJob
from app.modules.video import render, script as script_mod, tts

logger = logging.getLogger(__name__)

STAGES = [
    (10, "scripting", "Script likha ja raha hai (AI)"),
    (35, "tts", "Voiceover ban rahi hai"),
    (75, "rendering", "Slides + video render ho rahe hain"),
    (100, "ready", "Video tayyar hai"),
]


def _work_root(org_id: str, job_id: str) -> Path:
    base = Path(__file__).resolve().parents[3]  # backend/
    root = base / "data" / "videos" / org_id / job_id
    root.mkdir(parents=True, exist_ok=True)
    return root


async def run_job(job_id: str, org_id: str, user_id: str,
                  topic: str, language: str, provider: str | None = None) -> None:
    from app.core.database import SessionLocal

    async with SessionLocal() as db:
        job = await db.get(VideoJob, job_id)
        if job is None:
            logger.error("video job %s vanished before start", job_id)
            return

        async def set_stage(progress: int, status: str, stage: str) -> None:
            job.progress = progress
            job.status = status
            job.stage = stage
            await db.commit()

        try:
            await set_stage(10, "scripting", STAGES[0][2])

            # 1. script + YouTube metadata from the LLM
            pkg = await script_mod.generate_script(topic, language, provider=provider)
            job.title = pkg["title"]
            job.description = pkg["description"]
            job.hashtags = pkg["hashtags"]
            job.script = pkg
            await db.commit()

            # 2. voiceover per scene (edge-tts → mp3 + word timings)
            workdir = _work_root(org_id, job_id)
            audio_dir = workdir / "audio"
            audio_dir.mkdir(exist_ok=True)
            clips: list[render.SceneClip] = []
            total = len(pkg["scenes"])
            voice_used: str | None = None
            for i, scene in enumerate(pkg["scenes"], start=1):
                narration = await tts.synthesize(
                    scene["narration"], audio_dir / f"scene_{i:02d}", language,
                )
                voice_used = narration.engine
                clips.append(render.SceneClip(
                    narration=narration, heading=scene["heading"],
                    body=scene["text"], index=i, total=total,
                ))
                pct = 35 + int(40 * i / total)
                job.progress = pct
                job.stage = f"Voiceover {i}/{total}"
                await db.commit()
            job.voice = voice_used
            await db.commit()

            # 3. slides + ffmpeg render (CPU-bound → thread)
            job.progress = 80
            job.stage = STAGES[2][2]
            await db.commit()
            video_path, srt_path, duration = await asyncio.to_thread(
                render.run, clips, workdir, workdir,
            )

            # 4. copy-paste metadata file (title/description/hashtags)
            meta_path = workdir / "metadata.txt"
            tags_line = " ".join(f"#{h}" for h in pkg["hashtags"])
            meta_path.write_text(
                f"TITLE\n{pkg['title']}\n\nDESCRIPTION\n{pkg['description']}"
                f"\n\nHASHTAGS\n{tags_line}\n\nDURATION\n{duration:.0f}s\n",
                encoding="utf-8",
            )

            job.video_path = str(video_path)
            job.srt_path = str(srt_path)
            job.meta_path = str(meta_path)
            job.progress = 100
            job.status = "ready"
            job.stage = f"Tayyar ({duration:.0f}s video)"
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()
            logger.info("video job %s ready: %s", job_id, video_path.name)

        except Exception as exc:  # noqa: BLE001 — must never crash the app
            logger.exception("video job %s failed", job_id)
            job.status = "failed"
            job.stage = "Failed"
            job.error = str(exc)[:2000]
            job.finished_at = datetime.now(timezone.utc)
            await db.commit()
