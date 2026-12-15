"""Client outreach API — find leads → AI proposal → approval → email.

Every send goes through the existing `send_email` approval + SMTP/outbox
honesty path: approved = actually sent (or stored `not_sent_no_smtp`).
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.models.crm import Lead
from app.models.identity import Organization
from app.models.work import Task
from app.modules.outreach import draft_proposal, find_clients, finder_status

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/outreach", tags=["outreach"])

ViewDep = Annotated[CurrentUser, Depends(require_permission("crm.view"))]
LeadDep = Annotated[CurrentUser, Depends(require_permission("crm.lead.manage"))]
TaskDep = Annotated[CurrentUser, Depends(require_permission("task.create"))]


class FindIn(BaseModel):
    query: str = Field(min_length=2, max_length=300)
    location: str = Field(default="", max_length=200)
    limit: int = Field(default=5, ge=1, le=10)


class CandidateIn(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    company: str | None = Field(default=None, max_length=255)
    email: str | None = Field(default=None, max_length=320)
    phone: str | None = Field(default=None, max_length=32)
    title: str | None = Field(default=None, max_length=255)
    source: str | None = Field(default=None, max_length=100)


class ImportIn(BaseModel):
    candidates: list[CandidateIn] = Field(default_factory=list, max_length=20)


class DraftIn(BaseModel):
    lead_id: str
    offer: str = Field(min_length=3, max_length=1000)
    language: str = Field(default="en")


class SendIn(BaseModel):
    lead_id: str
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=5000)


class FollowupIn(BaseModel):
    lead_id: str
    days: int = Field(default=2, ge=1, le=60)


async def _get_lead(db, org_id: str, lead_id: str) -> Lead:
    lead = await db.scalar(select(Lead).where(
        Lead.id == lead_id, Lead.organization_id == org_id))
    if not lead:
        raise NotFound("Lead")
    return lead


@router.get("/status")
async def status(ctx: ViewDep) -> dict:
    """Finder provider keys + WhatsApp — honest configured/not_configured."""
    from app.modules.whatsapp import status as whatsapp_status

    return {**finder_status(), "whatsapp": whatsapp_status()}


@router.post("/find")
async def find(body: FindIn, ctx: ViewDep, db: DbSession) -> dict:
    """Search potential clients (Places/Hunter). Keys missing -> not_configured."""
    out = await find_clients(body.query, body.location, body.limit)
    await record_audit(
        db, organization_id=ctx.org_id, action="outreach.find",
        actor_user_id=ctx.user_id, entity="lead_finder",
        detail={"query": body.query, "status": out["status"],
                "results": len(out["results"])},
    )
    await db.commit()
    return out


@router.post("/import", status_code=201)
async def import_candidates(body: ImportIn, ctx: LeadDep, db: DbSession) -> dict:
    """Selected finder results -> CRM leads (email-deduped, honest sources)."""
    created, skipped = [], 0
    for c in body.candidates:
        if c.email:
            exists = await db.scalar(select(Lead).where(
                Lead.organization_id == ctx.org_id,
                Lead.email == c.email))
            if exists:
                skipped += 1
                continue
        lead = Lead(
            id=str(uuid.uuid4()), organization_id=ctx.org_id,
            name=c.name[:255], company=(c.company or None),
            email=(c.email or None), phone=(c.phone or None),
            source=(c.source or "client_finder")[:100],
            notes=(f"Title: {c.title}" if c.title else None),
            owner_user_id=ctx.user_id,
            created_at=datetime.now(timezone.utc),
        )
        db.add(lead)
        created.append(lead.id)
    if created:
        await record_audit(
            db, organization_id=ctx.org_id, action="outreach.import",
            actor_user_id=ctx.user_id, entity="lead",
            detail={"created": len(created), "skipped_duplicates": skipped},
        )
        await db.commit()
    return {"created": len(created), "skipped_duplicates": skipped,
            "ids": created}


@router.post("/draft")
async def draft(body: DraftIn, ctx: ViewDep, db: DbSession) -> dict:
    """AI proposal email for a CRM lead — DRAFT only, nothing is sent."""
    lead = await _get_lead(db, ctx.org_id, body.lead_id)
    org = await db.get(Organization, ctx.org_id)
    sender = (org.name if org else "Our team")
    if body.language not in ("en", "roman_ur"):
        raise ValidationFailed("Language must be 'en' or 'roman_ur'.")
    out = await draft_proposal(
        lead_name=lead.name, company=lead.company or "", offer=body.offer,
        sender=sender, language=body.language)
    await record_audit(
        db, organization_id=ctx.org_id, action="outreach.draft",
        actor_user_id=ctx.user_id, entity="lead", entity_id=lead.id,
        detail={"generated_by": out.get("generated_by")},
    )
    await db.commit()
    return {"lead_id": lead.id, "to": lead.email, **out}


@router.post("/send")
async def send(body: SendIn, ctx: LeadDep, db: DbSession) -> dict:
    """Approval-gated email: nothing sends until a human approves."""
    lead = await _get_lead(db, ctx.org_id, body.lead_id)
    if not lead.email:
        raise ValidationFailed("Is lead ka email nahi hai — pehle CRM me "
                               "email add karein.")
    from app.modules.agents.orchestrator import ToolContext, request_approval

    tctx = ToolContext(db=db, org_id=ctx.org_id, user_id=ctx.user_id, role=ctx.role)
    approval = await request_approval(
        tctx,
        action="send_email",
        target=f"outreach email → {lead.email}",
        payload={"to": lead.email, "subject": body.subject,
                 "body": body.body, "lead_id": lead.id},
        risk_level="high",
    )
    await record_audit(
        db, organization_id=ctx.org_id, action="outreach.send_requested",
        actor_user_id=ctx.user_id, entity="lead", entity_id=lead.id,
        detail={"to": lead.email, "approval_id": approval.id},
    )
    await db.commit()
    return {"status": "approval_required", "approval_id": approval.id,
            "to": lead.email}


@router.post("/followup")
async def followup(body: FollowupIn, ctx: TaskDep, db: DbSession) -> dict:
    """Reminder task due in N days — uses the existing Tasks system."""
    lead = await _get_lead(db, ctx.org_id, body.lead_id)
    due = datetime.now(timezone.utc) + timedelta(days=body.days)
    task = Task(
        id=str(uuid.uuid4()), organization_id=ctx.org_id,
        title=f"Follow up with {lead.name}"
              + (f" ({lead.company})" if lead.company else ""),
        description=f"Outreach follow-up — lead {lead.id}, "
                    f"email {lead.email or 'n/a'}.",
        priority="medium", due_date=due,
        created_by=ctx.user_id, created_at=datetime.now(timezone.utc),
    )
    db.add(task)
    await record_audit(
        db, organization_id=ctx.org_id, action="outreach.followup",
        actor_user_id=ctx.user_id, entity="lead", entity_id=lead.id,
        detail={"task_id": task.id, "due": due.isoformat()},
    )
    await db.commit()
    return {"created": True, "task_id": task.id,
            "title": task.title, "due": due.isoformat()}
