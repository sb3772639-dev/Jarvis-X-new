"""HR API — employees, attendance, leave, recruitment candidates (org-scoped)."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import Conflict, Forbidden, NotFound
from app.models.hr import Attendance, Candidate, Employee, LeaveRequest
from app.services import sheets as sheets_engine

router = APIRouter(prefix="/hr", tags=["hr"])


# ------------------------------------------------------------------ schemas
class EmployeeIn(BaseModel):
    employee_code: str = Field(min_length=1, max_length=50)
    full_name: str = Field(min_length=2, max_length=255)
    designation: str | None = None
    department_id: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    join_date: date | None = None
    base_salary: float | None = Field(default=None, ge=0)
    currency: str = Field(default="USD", max_length=3)


class EmployeeUpdateIn(BaseModel):
    full_name: str | None = None
    designation: str | None = None
    department_id: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    status: Literal["active", "probation", "on_leave", "terminated"] | None = None
    base_salary: float | None = Field(default=None, ge=0)


class AttendanceIn(BaseModel):
    employee_id: str
    work_date: date
    status: Literal["present", "absent", "late", "leave", "remote", "holiday"] = "present"
    check_in: datetime | None = None
    check_out: datetime | None = None
    notes: str | None = None


class LeaveIn(BaseModel):
    employee_id: str
    leave_type: Literal["annual", "sick", "unpaid", "parental", "other"] = "annual"
    start_date: date
    end_date: date
    reason: str | None = None


class CandidateIn(BaseModel):
    job_title: str = Field(min_length=2, max_length=255)
    full_name: str = Field(min_length=2, max_length=255)
    email: EmailStr | None = None
    phone: str | None = None
    notes: str | None = None


def _emp_dict(e: Employee) -> dict:
    return {
        "id": e.id, "employee_code": e.employee_code, "full_name": e.full_name,
        "designation": e.designation, "department_id": e.department_id,
        "email": e.email, "phone": e.phone,
        "join_date": e.join_date.isoformat() if e.join_date else None,
        "status": e.status, "base_salary": float(e.base_salary) if e.base_salary is not None else None,
        "currency": e.currency,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }


# ------------------------------------------------------------------ employees
@router.get("/employees")
async def list_employees(
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.view"))],
    db: DbSession,
    status: str | None = None,
    department_id: str | None = None,
    q: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
) -> dict:
    query = select(Employee).where(Employee.organization_id == ctx.org_id)
    if status:
        query = query.where(Employee.status == status)
    if department_id:
        query = query.where(Employee.department_id == department_id)
    if q:
        like = f"%{q}%"
        query = query.where(
            (Employee.full_name.ilike(like)) | (Employee.employee_code.ilike(like))
            | (Employee.email.ilike(like))
        )
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.scalars(query.order_by(Employee.full_name).limit(limit))).all()
    return {"total": total or 0, "items": [_emp_dict(e) for e in rows]}


@router.get("/employees/export")
async def export_employees(
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.view"))],
    db: DbSession,
    format: Literal["xlsx", "csv"] = "xlsx",
) -> Response:
    """Workers sheet → real .xlsx (or CSV with UTF-8 BOM) download."""
    rows = (
        await db.scalars(
            select(Employee)
            .where(Employee.organization_id == ctx.org_id)
            .order_by(Employee.full_name)
        )
    ).all()
    header = [
        "Employee Code", "Full Name", "Designation", "Email", "Phone",
        "Join Date", "Status", "Base Salary", "Currency",
    ]
    data = [
        [
            e.employee_code, e.full_name, e.designation or "", e.email or "",
            e.phone or "",
            e.join_date.isoformat() if e.join_date else "",
            e.status,
            float(e.base_salary) if e.base_salary is not None else "",
            e.currency or "",
        ]
        for e in rows
    ]
    table = [header, *data]
    if format == "csv":
        content = sheets_engine.build_csv(table)
        media = "text/csv; charset=utf-8"
        fname = "employees.csv"
    else:
        content = sheets_engine.build_xlsx([("Employees", table)])
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        fname = "employees.xlsx"
    await record_audit(
        db, organization_id=ctx.org_id, action="hr.employees.export",
        actor_user_id=ctx.user_id, entity="employee",
        detail={"format": format, "rows": len(data)},
    )
    await db.commit()
    return Response(
        content=content, media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.post("/employees", status_code=201)
async def create_employee(
    body: EmployeeIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.employee.manage"))],
    db: DbSession,
) -> dict:
    dup = await db.scalar(
        select(Employee).where(
            Employee.organization_id == ctx.org_id,
            Employee.employee_code == body.employee_code,
        )
    )
    if dup:
        raise Conflict("Employee code already exists in this organization.")
    e = Employee(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        employee_code=body.employee_code, full_name=body.full_name,
        designation=body.designation, department_id=body.department_id,
        email=body.email, phone=body.phone, join_date=body.join_date,
        base_salary=body.base_salary, currency=body.currency.upper(),
        created_at=datetime.now(timezone.utc),
    )
    db.add(e)
    await record_audit(
        db, organization_id=ctx.org_id, action="hr.employee.create",
        actor_user_id=ctx.user_id, entity="employee", entity_id=e.id,
        detail={"name": e.full_name, "code": e.employee_code},
    )
    await db.commit()
    return {"id": e.id, "created": True, "employee": _emp_dict(e)}


@router.patch("/employees/{employee_id}")
async def update_employee(
    employee_id: str,
    body: EmployeeUpdateIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.employee.manage"))],
    db: DbSession,
) -> dict:
    e = await db.scalar(
        select(Employee).where(
            Employee.id == employee_id, Employee.organization_id == ctx.org_id
        )
    )
    if not e:
        raise NotFound("Employee")
    data = body.model_dump(exclude_none=True)
    for k, v in data.items():
        setattr(e, k, v)
    await record_audit(
        db, organization_id=ctx.org_id, action="hr.employee.update",
        actor_user_id=ctx.user_id, entity="employee", entity_id=employee_id, detail=data,
    )
    await db.commit()
    return {"updated": True, "employee": _emp_dict(e)}


@router.delete("/employees/{employee_id}")
async def delete_employee(
    employee_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.employee.manage"))],
    db: DbSession,
) -> dict:
    e = await db.scalar(
        select(Employee).where(
            Employee.id == employee_id, Employee.organization_id == ctx.org_id
        )
    )
    if not e:
        raise NotFound("Employee")
    await db.delete(e)
    await record_audit(
        db, organization_id=ctx.org_id, action="hr.employee.delete",
        actor_user_id=ctx.user_id, entity="employee", entity_id=employee_id,
        detail={"name": e.full_name},
    )
    await db.commit()
    return {"deleted": True}


# ------------------------------------------------------------------ attendance
@router.get("/attendance")
async def list_attendance(
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.view"))],
    db: DbSession,
    employee_id: str | None = None,
    from_date: date | None = None,
    to_date: date | None = None,
    limit: int = Query(default=200, ge=1, le=500),
) -> list[dict]:
    query = select(Attendance).where(Attendance.organization_id == ctx.org_id)
    if employee_id:
        query = query.where(Attendance.employee_id == employee_id)
    if from_date:
        query = query.where(Attendance.work_date >= from_date)
    if to_date:
        query = query.where(Attendance.work_date <= to_date)
    rows = (
        await db.scalars(query.order_by(Attendance.work_date.desc()).limit(limit))
    ).all()
    return [
        {
            "id": a.id, "employee_id": a.employee_id,
            "work_date": a.work_date.isoformat(), "status": a.status,
            "check_in": a.check_in.isoformat() if a.check_in else None,
            "check_out": a.check_out.isoformat() if a.check_out else None,
            "notes": a.notes,
        }
        for a in rows
    ]


@router.post("/attendance", status_code=201)
async def mark_attendance(
    body: AttendanceIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.attendance.manage"))],
    db: DbSession,
) -> dict:
    emp = await db.scalar(
        select(Employee).where(
            Employee.id == body.employee_id, Employee.organization_id == ctx.org_id
        )
    )
    if not emp:
        raise NotFound("Employee")
    existing = await db.scalar(
        select(Attendance).where(
            Attendance.organization_id == ctx.org_id,
            Attendance.employee_id == body.employee_id,
            Attendance.work_date == body.work_date,
        )
    )
    if existing:
        existing.status = body.status
        existing.check_in = body.check_in
        existing.check_out = body.check_out
        existing.notes = body.notes
        await db.commit()
        return {"id": existing.id, "updated": True}
    a = Attendance(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        employee_id=body.employee_id, work_date=body.work_date,
        status=body.status, check_in=body.check_in, check_out=body.check_out,
        notes=body.notes, created_at=datetime.now(timezone.utc),
    )
    db.add(a)
    await db.commit()
    return {"id": a.id, "created": True}


# ------------------------------------------------------------------ leave
@router.get("/leave")
async def list_leave(
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.view"))],
    db: DbSession,
    status: str | None = None,
    employee_id: str | None = None,
) -> list[dict]:
    query = select(LeaveRequest).where(LeaveRequest.organization_id == ctx.org_id)
    if status:
        query = query.where(LeaveRequest.status == status)
    if employee_id:
        query = query.where(LeaveRequest.employee_id == employee_id)
    rows = (await db.scalars(query.order_by(LeaveRequest.created_at.desc()))).all()
    return [
        {
            "id": r.id, "employee_id": r.employee_id, "leave_type": r.leave_type,
            "start_date": r.start_date.isoformat(), "end_date": r.end_date.isoformat(),
            "reason": r.reason, "status": r.status, "decided_by": r.decided_by,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]


@router.post("/leave", status_code=201)
async def request_leave(
    body: LeaveIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.attendance.manage"))],
    db: DbSession,
) -> dict:
    emp = await db.scalar(
        select(Employee).where(
            Employee.id == body.employee_id, Employee.organization_id == ctx.org_id
        )
    )
    if not emp:
        raise NotFound("Employee")
    if body.end_date < body.start_date:
        from app.core.errors import ValidationFailed

        raise ValidationFailed("end_date cannot be before start_date.")
    r = LeaveRequest(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        employee_id=body.employee_id, leave_type=body.leave_type,
        start_date=body.start_date, end_date=body.end_date, reason=body.reason,
        created_at=datetime.now(timezone.utc),
    )
    db.add(r)
    await record_audit(
        db, organization_id=ctx.org_id, action="hr.leave.request",
        actor_user_id=ctx.user_id, entity="leave_request", entity_id=r.id,
        detail={"type": body.leave_type, "from": str(body.start_date), "to": str(body.end_date)},
    )
    await db.commit()
    return {"id": r.id, "created": True, "status": "pending"}


class LeaveDecisionIn(BaseModel):
    decision: Literal["approved", "rejected"]
    reason: str | None = None


@router.post("/leave/{leave_id}/decide")
async def decide_leave(
    leave_id: str,
    body: LeaveDecisionIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("approval.decide"))],
    db: DbSession,
) -> dict:
    r = await db.scalar(
        select(LeaveRequest).where(
            LeaveRequest.id == leave_id,
            LeaveRequest.organization_id == ctx.org_id,
        )
    )
    if not r:
        raise NotFound("Leave request")
    if r.status != "pending":
        from app.core.errors import Conflict

        raise Conflict(f"Request already {r.status}.")
    r.status = body.decision
    r.decided_by = ctx.user_id
    r.decided_at = datetime.now(timezone.utc)
    await record_audit(
        db, organization_id=ctx.org_id, action=f"hr.leave.{body.decision}",
        actor_user_id=ctx.user_id, entity="leave_request", entity_id=leave_id,
        detail={"reason": body.reason},
    )
    await db.commit()
    return {"status": r.status}


# ------------------------------------------------------------------ recruitment
@router.get("/candidates")
async def list_candidates(
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.view"))],
    db: DbSession,
    stage: str | None = None,
    job_title: str | None = None,
    limit: int = Query(default=100, ge=1, le=200),
) -> dict:
    query = select(Candidate).where(Candidate.organization_id == ctx.org_id)
    if stage:
        query = query.where(Candidate.stage == stage)
    if job_title:
        query = query.where(Candidate.job_title.ilike(f"%{job_title}%"))
    total = await db.scalar(select(func.count()).select_from(query.subquery()))
    rows = (await db.scalars(query.order_by(Candidate.created_at.desc()).limit(limit))).all()
    return {
        "total": total or 0,
        "items": [
            {
                "id": c.id, "job_title": c.job_title, "full_name": c.full_name,
                "email": c.email, "phone": c.phone, "stage": c.stage,
                "resume_document_id": c.resume_document_id,
                "ai_screen_summary": c.ai_screen_summary, "ai_score": c.ai_score,
                "notes": c.notes,
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in rows
        ],
    }


@router.post("/candidates", status_code=201)
async def create_candidate(
    body: CandidateIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.recruit.manage"))],
    db: DbSession,
) -> dict:
    c = Candidate(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        job_title=body.job_title, full_name=body.full_name,
        email=body.email, phone=body.phone, notes=body.notes,
        created_at=datetime.now(timezone.utc),
    )
    db.add(c)
    await record_audit(
        db, organization_id=ctx.org_id, action="hr.candidate.create",
        actor_user_id=ctx.user_id, entity="candidate", entity_id=c.id,
        detail={"name": c.full_name, "job": c.job_title},
    )
    await db.commit()
    return {"id": c.id, "created": True}


class CandidateStageIn(BaseModel):
    stage: Literal["applied", "screening", "interview", "offer", "hired", "rejected"]
    notes: str | None = None


@router.patch("/candidates/{candidate_id}")
async def update_candidate(
    candidate_id: str,
    body: CandidateStageIn,
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.recruit.manage"))],
    db: DbSession,
) -> dict:
    c = await db.scalar(
        select(Candidate).where(
            Candidate.id == candidate_id, Candidate.organization_id == ctx.org_id
        )
    )
    if not c:
        raise NotFound("Candidate")
    c.stage = body.stage
    if body.notes:
        c.notes = f"{c.notes}\n---\n{body.notes}" if c.notes else body.notes
    await record_audit(
        db, organization_id=ctx.org_id, action="hr.candidate.stage",
        actor_user_id=ctx.user_id, entity="candidate", entity_id=candidate_id,
        detail={"stage": body.stage},
    )
    await db.commit()
    return {"updated": True, "stage": c.stage}


@router.delete("/candidates/{candidate_id}")
async def delete_candidate(
    candidate_id: str,
    ctx: Annotated[CurrentUser, Depends(require_permission("hr.recruit.manage"))],
    db: DbSession,
) -> dict:
    c = await db.scalar(
        select(Candidate).where(
            Candidate.id == candidate_id, Candidate.organization_id == ctx.org_id
        )
    )
    if not c:
        raise NotFound("Candidate")
    await db.delete(c)
    await record_audit(
        db, organization_id=ctx.org_id, action="hr.candidate.delete",
        actor_user_id=ctx.user_id, entity="candidate", entity_id=candidate_id,
    )
    await db.commit()
    return {"deleted": True}
