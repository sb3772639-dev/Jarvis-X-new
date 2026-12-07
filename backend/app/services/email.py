"""Email delivery service.

If SMTP is configured → real delivery via SMTP (TLS).
If not → messages are stored in the outbox with status 'not_sent_no_smtp'.
The system NEVER claims an email was sent when it was not.
"""
from __future__ import annotations

import logging
import smtplib
import uuid
from datetime import datetime, timezone
from email.mime.text import MIMEText
from typing import Any

from sqlalchemy import JSON, DateTime, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.config import settings
from app.core.database import Base

logger = logging.getLogger(__name__)


class OutboxMessage(Base):
    """Persisted record of every attempted/queued outbound email."""

    __tablename__ = "outbox_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    recipient: Mapped[str] = mapped_column(String(320))
    subject: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="queued")
    # queued | sent | not_sent_no_smtp | failed
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


async def send_email_message(
    *,
    to: str,
    subject: str,
    body: str,
    org_id: str,
    approval_id: str | None = None,
    db=None,
) -> dict[str, Any]:
    """Send one email for real, or record it as not-sent when SMTP is absent."""
    from sqlalchemy.ext.asyncio import AsyncSession

    record_id = str(uuid.uuid4())
    status = "queued"
    error: str | None = None
    sent_at: datetime | None = None

    if not settings.smtp_host:
        status = "not_sent_no_smtp"
        error = "SMTP_HOST not configured — message stored, NOT sent."
    else:
        try:
            msg = MIMEText(body, "plain", "utf-8")
            msg["Subject"] = subject
            msg["From"] = settings.smtp_from
            msg["To"] = to
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as s:
                s.ehlo()
                try:
                    s.starttls()
                    s.ehlo()
                except smtplib.SMTPNotSupportedError:
                    pass
                if settings.smtp_user:
                    s.login(settings.smtp_user, settings.smtp_password)
                s.sendmail(settings.smtp_from, [to], msg.as_string())
            status = "sent"
            sent_at = datetime.now(timezone.utc)
        except Exception as exc:
            status = "failed"
            error = f"{type(exc).__name__}: {exc}"
            logger.warning("email send failed: %s", error)

    if isinstance(db, AsyncSession):
        db.add(OutboxMessage(
            id=record_id, organization_id=org_id, recipient=to,
            subject=subject[:500], body=body, status=status, error=error,
            approval_id=approval_id, created_at=datetime.now(timezone.utc),
            sent_at=sent_at,
        ))
        await db.commit()

    return {"id": record_id, "status": status, "error": error}
