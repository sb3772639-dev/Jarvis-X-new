"""Projects, tasks and workflows API (org-scoped)."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, CurrentUserDep, DbSession, require_permission
from app.core.errors import Forbidden, NotFound
from app.models.work import Project, Task, Workflow

router = APIRouter(prefix="/work", tags=["work"])

# ------------------------------------------------------------------ schemas
class ProjectIn(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    description: str | None = None
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    due_date: datetime | None = None
    start_date: datetime | None = None


class ProjectUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    description: str | None = None
    status: Literal["planning", "active", "on_hold", "completed", "archived"] | None = None
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    due_date: datetime | None = None
    owner_user_id: str | None = None


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    description: str | None = None
    project_id: str | None = None
    priority: Literal["low", "medium", "high", "urgent"] = "medium"
    assignee_user_id: str | None = None
    due_date: datetime | None = None
    tags: list[str] = Field(default_factory=list)


class TaskUpdateIn(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    description: str | None = None
    status: Literal["todo", "in_progress", "review", "blocked", "done", "cancelled"] | None = None
    priority: Literal["low", "medium", "high", "urgent"] | None = None
    assignee_user_id: str | None = None
    due_date: datetime | None = None
    project_id: str | None = None
    tags: list[str] | None = None


class WorkflowIn(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    description: str | None = None
    trigger_type: Literal["manual", "schedule", "event"] = "manual"
    trigger_config: dict = Field(default_factory=dict)
    definition: dict = Field(default_factory=dict)
    # Default OFF (manual workflows must be activated to be picked up by
    # the scheduler). The UI only sets this when the user explicitly asks
    # for auto-run at creation time.
    is_active: bool = False

    @model_validator(mode="after")
    def validate_event_trigger(self):
        if self.trigger_type == "event":
            from app.core.scheduler import SUPPORTED_EVENTS

            event = self.trigger_config.get("event")
            if not isinstance(event, str) or event not in SUPPORTED_EVENTS:
                raise ValueError(
                    "Event workflows need a supported trigger_config.event."
                )
        return self


def _task_dict(t: Task) -> dict:
    return {
        "id": t.id,
        "title": t.title,
        "description": t.description,
        "status": t.status,
        "priority": t.priority,
        "project_id": t.project_id,
        "assignee_user_id": t.assignee_user_id,
        "tags": json.loads(t.tags) if t.tags else [],
        "due_date": t.due_date.isoformat() if t.due_date else None,
        "created_by": t.created_by,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "completed_at": t.completed_at.isoformat() if t.completed_at else None,
    }


# ------------------------------------------------------------------ projects
@router.get("/projects")
async def list_projects(
    ctx: Annotated[CurrentUser, Depends(require_permission("task.view"))],
    db: DbSession,
    status: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
) -> list[dict]:
    q = select(Project).where(Project.organization_id == ctx.org_id)
    if status:
        q = q.where(Project.status == status)
    rows = (await db.scalars(q.order_by(Project.created_at.desc()).limit(limit))).all()
    return [
        {
            "id": p.id,
            "name": p.name,
            "description": p.description,
            "status": p.status,
            "priority": p.priority,
            "owner_user_id": p.owner_user_id,
            "due_date": p.due_date.isoformat() if p.due_date else None,
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p in rows
    ]


@router.post("/projects", status_code=201)
async def create_project(
    body: ProjectIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("project.manage"))],
    db: DbSession,
) -> dict:
    p = Project(
        id=str(uuid.uuid4()),
        organization_id=ctx.org_id,
        name=body.name,
        description=body.description,
        priority=body.priority,
        start_date=body.start_date,
        due_date=body.due_date,
        owner_user_id=ctx.user_id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(p)
    await record_audit(
        db, organization_id=ctx.org_id, action="project.create",
        actor_user_id=ctx.user_id, entity="project", entity_id=p.id,
        detail={"name": p.name},
    )
    await db.commit()
    return {"id": p.id, "created": True}


@router.patch("/projects/{project_id}")
async def update_project(
    project_id: str,
    body: ProjectUpdateIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("project.manage"))],
    db: DbSession,
) -> dict:
    p = await db.scalar(
        select(Project).where(Project.id == project_id, Project.organization_id == ctx.org_id)
    )
    if not p:
        raise NotFound("Project")
    data = body.model_dump(exclude_none=True)
    for k, v in data.items():
        setattr(p, k, v)
    await record_audit(
        db, organization_id=ctx.org_id, action="project.update",
        actor_user_id=ctx.user_id, entity="project", entity_id=project_id, detail=data,
    )
    await db.commit()
    return {"updated": True}


@router.delete("/projects/{project_id}")
async def delete_project(
    project_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("project.manage"))],
    db: DbSession,
) -> dict:
    p = await db.scalar(
        select(Project).where(Project.id == project_id, Project.organization_id == ctx.org_id)
    )
    if not p:
        raise NotFound("Project")
    await db.delete(p)
    await record_audit(
        db, organization_id=ctx.org_id, action="project.delete",
        actor_user_id=ctx.user_id, entity="project", entity_id=project_id,
        detail={"name": p.name},
    )
    await db.commit()
    return {"deleted": True}


# ------------------------------------------------------------------ tasks
@router.get("/tasks")
async def list_tasks(
    ctx: Annotated[CurrentUser, Depends(require_permission("task.view"))],
    db: DbSession,
    status: str | None = None,
    priority: str | None = None,
    project_id: str | None = None,
    assignee: str | None = None,
    mine: bool = False,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict:
    q = select(Task).where(Task.organization_id == ctx.org_id)
    if status:
        q = q.where(Task.status == status)
    if priority:
        q = q.where(Task.priority == priority)
    if project_id:
        q = q.where(Task.project_id == project_id)
    if assignee:
        q = q.where(Task.assignee_user_id == assignee)
    if mine:
        q = q.where(Task.assignee_user_id == ctx.user_id)

    total = await db.scalar(
        select(func.count()).select_from(q.subquery())
    )
    rows = (
        await db.scalars(
            q.order_by(Task.created_at.desc()).limit(limit).offset(offset)
        )
    ).all()
    return {"total": total or 0, "items": [_task_dict(t) for t in rows]}


@router.post("/tasks", status_code=201)
async def create_task(
    body: TaskIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("task.create"))],
    db: DbSession,
    background_tasks: BackgroundTasks,
) -> dict:
    if body.project_id:
        proj = await db.scalar(
            select(Project).where(
                Project.id == body.project_id, Project.organization_id == ctx.org_id
            )
        )
        if not proj:
            raise NotFound("Project")
    t = Task(
        id=str(uuid.uuid4()),
        organization_id=ctx.org_id,
        project_id=body.project_id,
        title=body.title,
        description=body.description,
        priority=body.priority,
        assignee_user_id=body.assignee_user_id,
        due_date=body.due_date,
        tags=json.dumps(body.tags),
        created_by=ctx.user_id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(t)
    await record_audit(
        db, organization_id=ctx.org_id, action="task.create",
        actor_user_id=ctx.user_id, entity="task", entity_id=t.id,
        detail={"title": t.title},
    )
    await db.commit()
    from app.core.scheduler import run_event_workflows

    background_tasks.add_task(run_event_workflows, ctx.org_id, "work.task.created")
    return {"id": t.id, "created": True, "task": _task_dict(t)}


@router.patch("/tasks/{task_id}")
async def update_task(
    task_id: str,
    body: TaskUpdateIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("task.edit"))],
    db: DbSession,
    background_tasks: BackgroundTasks,
) -> dict:
    t = await db.scalar(
        select(Task).where(Task.id == task_id, Task.organization_id == ctx.org_id)
    )
    if not t:
        raise NotFound("Task")

    # Non-managers may only edit tasks assigned to them
    from app.core.permissions import has_permission

    is_privileged = has_permission(ctx.role, "task.assign")
    if not is_privileged and t.assignee_user_id != ctx.user_id:
        raise Forbidden("You can only edit tasks assigned to you.")

    data = body.model_dump(exclude_none=True)
    if "tags" in data and data["tags"] is not None:
        data["tags"] = json.dumps(data["tags"])
    old_status = t.status
    for k, v in data.items():
        setattr(t, k, v)
    if t.status == "done" and old_status != "done":
        t.completed_at = datetime.now(timezone.utc)
    elif t.status != "done":
        t.completed_at = None

    await record_audit(
        db, organization_id=ctx.org_id, action="task.update",
        actor_user_id=ctx.user_id, entity="task", entity_id=task_id, detail=data,
    )
    await db.commit()
    if t.status != old_status:
        from app.core.scheduler import run_event_workflows

        background_tasks.add_task(
            run_event_workflows, ctx.org_id, "work.task.status_changed"
        )
    return {"updated": True, "task": _task_dict(t)}


@router.delete("/tasks/{task_id}")
async def delete_task(
    task_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("task.delete"))],
    db: DbSession,
) -> dict:
    t = await db.scalar(
        select(Task).where(Task.id == task_id, Task.organization_id == ctx.org_id)
    )
    if not t:
        raise NotFound("Task")
    await db.delete(t)
    await record_audit(
        db, organization_id=ctx.org_id, action="task.delete",
        actor_user_id=ctx.user_id, entity="task", entity_id=task_id,
        detail={"title": t.title},
    )
    await db.commit()
    return {"deleted": True}


# ------------------------------------------------------------------ workflows
@router.get("/workflows")
async def list_workflows(
    ctx: Annotated[CurrentUser, Depends(require_permission("task.view"))],
    db: DbSession,
) -> list[dict]:
    rows = (
        await db.scalars(
            select(Workflow)
            .where(Workflow.organization_id == ctx.org_id)
            .order_by(Workflow.created_at.desc())
        )
    ).all()
    return [
        {
            "id": w.id,
            "name": w.name,
            "description": w.description,
            "trigger_type": w.trigger_type,
            "trigger_config": json.loads(w.trigger_config) if w.trigger_config else {},
            "definition": json.loads(w.definition) if w.definition else {},
            "is_active": w.is_active,
            "run_count": w.run_count,
            "last_run_at": w.last_run_at.isoformat() if w.last_run_at else None,
            "last_status": w.last_status,
            "created_at": w.created_at.isoformat() if w.created_at else None,
        }
        for w in rows
    ]


@router.post("/workflows", status_code=201)
async def create_workflow(
    body: WorkflowIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("workflow.manage"))],
    db: DbSession,
) -> dict:
    w = Workflow(
        id=str(uuid.uuid4()),
        organization_id=ctx.org_id,
        name=body.name,
        description=body.description,
        trigger_type=body.trigger_type,
        trigger_config=json.dumps(body.trigger_config),
        definition=json.dumps(body.definition),
        is_active=body.is_active,
        created_by=ctx.user_id,
        created_at=datetime.now(timezone.utc),
    )
    db.add(w)
    await record_audit(
        db, organization_id=ctx.org_id, action="workflow.create",
        actor_user_id=ctx.user_id, entity="workflow", entity_id=w.id,
        detail={"name": w.name, "is_active": body.is_active},
    )
    await db.commit()
    return {"id": w.id, "created": True, "is_active": w.is_active}


@router.patch("/workflows/{workflow_id}")
async def update_workflow(
    workflow_id: str,
    body: WorkflowIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("workflow.manage"))],
    db: DbSession,
) -> dict:
    w = await db.scalar(
        select(Workflow).where(
            Workflow.id == workflow_id, Workflow.organization_id == ctx.org_id
        )
    )
    if not w:
        raise NotFound("Workflow")
    w.name = body.name
    w.description = body.description
    w.trigger_type = body.trigger_type
    w.trigger_config = json.dumps(body.trigger_config)
    w.definition = json.dumps(body.definition)
    await record_audit(
        db, organization_id=ctx.org_id, action="workflow.update",
        actor_user_id=ctx.user_id, entity="workflow", entity_id=workflow_id,
    )
    await db.commit()
    return {"updated": True}


@router.post("/workflows/{workflow_id}/toggle")
async def toggle_workflow(
    workflow_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("workflow.manage"))],
    db: DbSession,
) -> dict:
    w = await db.scalar(
        select(Workflow).where(
            Workflow.id == workflow_id, Workflow.organization_id == ctx.org_id
        )
    )
    if not w:
        raise NotFound("Workflow")
    w.is_active = not w.is_active
    await record_audit(
        db, organization_id=ctx.org_id,
        action="workflow.activate" if w.is_active else "workflow.deactivate",
        actor_user_id=ctx.user_id, entity="workflow", entity_id=workflow_id,
    )
    await db.commit()
    return {"is_active": w.is_active}


@router.post("/workflows/{workflow_id}/run")
async def run_workflow_now(
    workflow_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("workflow.manage"))],
    db: DbSession,
) -> dict:
    """Execute a workflow immediately (same path the scheduler uses)."""
    w = await db.scalar(
        select(Workflow).where(
            Workflow.id == workflow_id, Workflow.organization_id == ctx.org_id
        )
    )
    if not w:
        raise NotFound("Workflow")
    from app.core.scheduler import run_workflow

    status = await run_workflow(db, w)
    return {
        "status": status,
        "run_count": w.run_count,
        "last_run_at": w.last_run_at.isoformat() if w.last_run_at else None,
    }


@router.delete("/workflows/{workflow_id}")
async def delete_workflow(
    workflow_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("workflow.manage"))],
    db: DbSession,
) -> dict:
    w = await db.scalar(
        select(Workflow).where(
            Workflow.id == workflow_id, Workflow.organization_id == ctx.org_id
        )
    )
    if not w:
        raise NotFound("Workflow")
    await db.delete(w)
    await record_audit(
        db, organization_id=ctx.org_id, action="workflow.delete",
        actor_user_id=ctx.user_id, entity="workflow", entity_id=workflow_id,
    )
    await db.commit()
    return {"deleted": True}


@router.get("/job-queue")
async def list_job_queue(
    ctx: Annotated[CurrentUser, Depends(require_permission("task.view"))],
    db: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> dict:
    """Durable job queue visibility (honest statuses, org-scoped).

    `pending` jobs are waiting (incl. retry backoff), `running` are in
    flight, `done` finished, `dead` exhausted their retries with
    `last_error` kept — nothing is ever silently dropped.
    """
    from app.models.queue import JobQueue

    rows = (
        await db.scalars(
            select(JobQueue)
            .where(JobQueue.organization_id == ctx.org_id)
            .order_by(JobQueue.created_at.desc())
            .limit(limit)
        )
    ).all()
    counts = dict(
        (await db.execute(
            select(JobQueue.status, func.count())
            .where(JobQueue.organization_id == ctx.org_id)
            .group_by(JobQueue.status)
        )).all()
    )
    return {
        "counts": {s: int(counts.get(s, 0))
                   for s in ("pending", "running", "done", "dead")},
        "jobs": [
            {"id": j.id, "kind": j.kind, "status": j.status,
             "attempts": j.attempts, "max_attempts": j.max_attempts,
             "run_at": j.run_at.isoformat() if j.run_at else None,
             "last_error": j.last_error,
             "created_at": j.created_at.isoformat() if j.created_at else None}
            for j in rows
        ],
    }
