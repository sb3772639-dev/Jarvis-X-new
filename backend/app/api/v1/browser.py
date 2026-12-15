"""Browser automation API — read-only Playwright ops, honest status.

- GET  /browser/status  — capability report (any signed-in user)
- POST /browser/open | /extract | /screenshot — require computer.use,
  honor emergency stop, audit-logged. Read-only: no clicks/form fills.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.audit import record_audit
from app.core.deps import CurrentUser, CurrentUserDep, DbSession, require_permission
from app.models.work import EmergencyStop
from app.modules import browser as browser_mod

router = APIRouter(prefix="/browser", tags=["browser"])

UseDep = Annotated[CurrentUser, Depends(require_permission("computer.use"))]
AuthDep = CurrentUserDep


class UrlIn(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


async def _guard(db, org_id: str) -> dict | None:
    """Emergency stop blocks every browser op (honest refusal, no run)."""
    stop = await db.get(EmergencyStop, org_id)
    if stop and stop.active:
        return {
            "status": "emergency_stop",
            "message": "Emergency stop active hai — browser op nahi chala. "
                       "Security page se band karo.",
        }
    return None


@router.get("/status")
async def status(ctx: AuthDep) -> dict:
    """Playwright installed or not — never pretended."""
    return browser_mod.status()


async def _run_op(body: UrlIn, ctx: UseDep, db: DbSession, op: str) -> dict:
    blocked = await _guard(db, ctx.org_id)
    if blocked:
        return blocked
    fn = {"open": browser_mod.open_page,
          "extract": browser_mod.extract_text,
          "screenshot": browser_mod.screenshot}[op]
    # Validate at the API boundary (the module re-checks as defense in
    # depth) so a bad URL never reaches the browser runner.
    try:
        browser_mod.validate_url(body.url)
    except ValueError as exc:
        out = {"status": "invalid_url", "url": body.url, "error": str(exc)}
    else:
        out = await fn(body.url)
    await record_audit(
        db, organization_id=ctx.org_id, action=f"browser.{op}",
        actor_user_id=ctx.user_id, entity="browser",
        detail={"url": body.url[:300], "result": out.get("status"),
                "final_url": str(out.get("final_url", ""))[:300]},
    )
    await db.commit()
    return out


@router.post("/open")
async def open_url(body: UrlIn, ctx: UseDep, db: DbSession) -> dict:
    """Navigate and report title/final URL (no content returned)."""
    return await _run_op(body, ctx, db, "open")


@router.post("/extract")
async def extract(body: UrlIn, ctx: UseDep, db: DbSession) -> dict:
    """Page ka visible text (read-only). Untrusted content — UI me as text."""
    return await _run_op(body, ctx, db, "extract")


@router.post("/screenshot")
async def shoot(body: UrlIn, ctx: UseDep, db: DbSession) -> dict:
    """PNG screenshot (base64) — visible viewport only."""
    return await _run_op(body, ctx, db, "screenshot")
