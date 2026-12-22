"""Work management models — projects, tasks, workflows, approval gates."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base

UUID = String(36)


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="planning")
    # planning | active | on_hold | completed | archived
    priority: Mapped[str] = mapped_column(String(10), default="medium")
    owner_user_id: Mapped[str | None] = mapped_column(UUID, nullable=True)
    start_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Task(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    project_id: Mapped[str | None] = mapped_column(
        UUID, ForeignKey("projects.id"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="todo", index=True)
    # todo | in_progress | review | blocked | done | cancelled
    priority: Mapped[str] = mapped_column(String(10), default="medium", index=True)
    # low | medium | high | urgent
    assignee_user_id: Mapped[str | None] = mapped_column(UUID, nullable=True, index=True)
    tags: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON array
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Workflow(Base):
    """Declarative automation: trigger → steps (agent/tool) → conditions."""

    __tablename__ = "workflows"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    trigger_type: Mapped[str] = mapped_column(String(20), default="manual")
    # manual | schedule | event
    trigger_config: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON
    definition: Mapped[str] = mapped_column(Text, default="{}")  # JSON steps
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    run_count: Mapped[int] = mapped_column(Integer, default=0)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    created_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Approval(Base):
    """Human-in-the-loop gate for sensitive agent/user actions."""

    __tablename__ = "approvals"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    requested_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    requested_by_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    action: Mapped[str] = mapped_column(String(100), index=True)
    # send_email | delete_file | financial_transaction | system_change |
    # computer_control | external_message
    target: Mapped[str | None] = mapped_column(String(500), nullable=True)
    payload: Mapped[str] = mapped_column(Text, default="{}")  # JSON
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    # pending | approved | rejected | expired | cancelled
    risk_level: Mapped[str] = mapped_column(String(10), default="medium")
    decided_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EmergencyStop(Base):
    """Org-wide kill switch for all agent execution."""

    __tablename__ = "emergency_stops"

    organization_id: Mapped[str] = mapped_column(UUID, primary_key=True)
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    activated_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TaskGraphRun(Base):
    """Dependency-aware multi-agent task graph run (spec §10).

    nodes = JSON array of node specs (id/agent/goal/depends_on/input/
    timeout/retries/risk). results = {node_id: {status, output, error,
    attempts, duration_ms, verification}} — har node ka asli outcome.
    messages = structured inter-agent messages (from/to/type/payload).
    """

    __tablename__ = "task_graph_runs"

    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    organization_id: Mapped[str] = mapped_column(UUID, index=True)
    goal: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="running", index=True)
    # running | completed | failed | cancelled
    nodes: Mapped[str] = mapped_column(Text, default="[]")
    results: Mapped[str] = mapped_column(Text, default="{}")
    messages: Mapped[str] = mapped_column(Text, default="[]")
    progress: Mapped[int] = mapped_column(Integer, default=0)  # 0-100
    created_by: Mapped[str | None] = mapped_column(UUID, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
