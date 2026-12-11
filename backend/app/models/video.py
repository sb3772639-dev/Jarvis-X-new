"""Video automation models — AI-generated videos for YouTube."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

UUID = String(36)


class VideoJob(Base):
    """One generated video: script → voiceover → slides → MP4 + captions.

    status flow: queued → scripting → tts → rendering → ready | failed
    """

    __tablename__ = "video_jobs"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    created_by: Mapped[str] = mapped_column(UUID)

    topic: Mapped[str] = mapped_column(Text)
    # en | roman_ur | ur
    language: Mapped[str] = mapped_column(String(10), default="en")
    voice: Mapped[str | None] = mapped_column(String(60), nullable=True)

    status: Mapped[str] = mapped_column(String(20), default="queued", index=True)
    # queued | scripting | tts | rendering | ready | failed
    stage: Mapped[str] = mapped_column(String(200), default="Waiting in queue")
    progress: Mapped[int] = mapped_column(Integer, default=0)

    # LLM-produced packaging (YouTube metadata + scenes)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    hashtags: Mapped[list] = mapped_column(JSON, default=list)
    script: Mapped[dict] = mapped_column(JSON, default=dict)

    video_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    srt_path: Mapped[str | None] = mapped_column(Text, nullable=True)
    meta_path: Mapped[str | None] = mapped_column(Text, nullable=True)

    youtube_id: Mapped[str | None] = mapped_column(String(30), nullable=True)
    youtube_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
