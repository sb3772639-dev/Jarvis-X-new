"""AI models — conversations, messages, long-term memory, agent runs."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

UUID = String(36)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    user_id: Mapped[str] = mapped_column(UUID, ForeignKey("users.id"), index=True)
    title: Mapped[str] = mapped_column(String(500), default="New conversation")
    agent: Mapped[str] = mapped_column(String(50), default="jarvis")  # jarvis | specialist name
    locale: Mapped[str] = mapped_column(String(10), default="en")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    conversation_id: Mapped[str] = mapped_column(
        UUID, ForeignKey("conversations.id"), index=True
    )
    role: Mapped[str] = mapped_column(String(20))  # user | assistant | tool | system
    content: Mapped[str] = mapped_column(Text)
    agent: Mapped[str | None] = mapped_column(String(50), nullable=True)
    tokens_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class MemoryEntry(Base):
    """Org/user scoped long-term memory injected into prompts (token budgeted)."""

    __tablename__ = "memory_entries"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", "key", name="uq_memory_key"),
    )

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    user_id: Mapped[str | None] = mapped_column(UUID, nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(30), default="fact")
    # preference | fact | task_summary | instruction
    key: Mapped[str] = mapped_column(String(255))
    value: Mapped[str] = mapped_column(Text)
    importance: Mapped[int] = mapped_column(Integer, default=5)  # 1-10
    # Optional semantic embedding (JSON float vector) for memory recall.
    # NULL when no embedding provider is configured — recall then falls
    # back to honest keyword matching, never a fake vector.
    embedding: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AgentRun(Base):
    """Execution trace of an autonomous agent run (plan → steps → result)."""

    __tablename__ = "agent_runs"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    initiated_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    goal: Mapped[str] = mapped_column(Text)
    agent: Mapped[str] = mapped_column(String(50), default="jarvis")
    plan: Mapped[list] = mapped_column(JSON, default=list)
    steps: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    # running | completed | failed | blocked_approval | stopped
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
