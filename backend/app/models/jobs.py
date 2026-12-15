"""Job tracker — LinkedIn & Jobs department (spec Part 10).

Honest scope: LinkedIn has NO free official job-search API, so this
table stores jobs the user saves (manually, or pasted through JARVIS)
with match scoring and application status tracking. Auto-search and
auto-apply stay BLOCKED (KNOWN_GAPS #16) — this module never invents
listings, companies, or application confirmations.

One table: job_tracker (org-scoped, auto-created by create_all).
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

UUID = String(36)

# Application lifecycle. Anything not in this set is rejected at the API
# boundary so the page can never show a bogus state.
JOB_STATUSES = (
    "saved",       # stored, not yet matched against the CV
    "matched",     # scored and deemed suitable
    "applied",     # user confirmed an application was submitted
    "interview",   # interview scheduled / invitation received
    "offered",     # offer received (only the user marks this)
    "rejected",    # rejected or ignored
    "withdrawn",   # withdrawn by the user
)


class JobTracker(Base):
    __tablename__ = "job_tracker"

    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=lambda: uuid.uuid4().hex)
    organization_id: Mapped[str] = mapped_column(
        UUID, ForeignKey("organizations.id"), index=True
    )
    created_by: Mapped[str | None] = mapped_column(UUID, nullable=True)

    title: Mapped[str] = mapped_column(String(300))
    company: Mapped[str] = mapped_column(String(200), default="")
    url: Mapped[str] = mapped_column(String(2048), default="")
    location: Mapped[str] = mapped_column(String(200), default="")
    # manual | pasted | url — HOW it entered the tracker (never faked)
    source: Mapped[str] = mapped_column(String(20), default="manual")
    status: Mapped[str] = mapped_column(String(20), default="saved")

    # 0-100 CV/job fit, NULL = not scored yet (honest "no score").
    match_score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    match_notes: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "company": self.company,
            "url": self.url,
            "location": self.location,
            "source": self.source,
            "status": self.status,
            "match_score": self.match_score,
            "match_notes": self.match_notes,
            "notes": self.notes,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


__all__ = ["JobTracker", "JOB_STATUSES"]
