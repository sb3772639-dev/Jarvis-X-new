"""Social media posts — AI caption + hashtags → approval → publish."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

UUID = String(36)


class SocialPost(Base):
    """One social media post.

    status flow: draft → pending_approval → approved → published
    | failed | not_configured | rejected

    `not_configured` is a first-class status: if platform credentials are
    missing we say so — never fake a published post.
    """

    __tablename__ = "social_posts"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    created_by: Mapped[str | None] = mapped_column(UUID, nullable=True)

    topic: Mapped[str] = mapped_column(Text)
    # en | roman_ur
    language: Mapped[str] = mapped_column(String(10), default="en")
    # ["facebook", "instagram", "x"]
    platforms: Mapped[list] = mapped_column(JSON, default=list)

    caption: Mapped[str] = mapped_column(Text, default="")
    hashtags: Mapped[list] = mapped_column(JSON, default=list)
    # Optional public image URL (required by Instagram's Graph API).
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(String(20), default="draft", index=True)
    approval_id: Mapped[str | None] = mapped_column(UUID, nullable=True, index=True)
    # per-platform outcome: {"facebook": {"status": "published", ...}, ...}
    results: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Optional schedule: after approval, scheduler publishes at this time.
    publish_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
