"""Subscription usage metering & limit enforcement."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.billing import Plan, Subscription, UsageRecord


def current_period(now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    return now.strftime("%Y-%m")


async def get_plan_limits(db: AsyncSession, org_id: str) -> tuple[dict, str]:
    """Return (limits, plan_code) for the org; free-tier defaults if missing."""
    sub = await db.scalar(
        select(Subscription).where(Subscription.organization_id == org_id)
    )
    if not sub:
        return (
            {"seats": 3, "ai_tokens_month": 50_000, "workflows": 3,
             "storage_mb": 256, "agent_runs_month": 20},
            "free",
        )
    plan = await db.get(Plan, sub.plan_id)
    if not plan:
        return ({}, "unknown")
    limits = dict(plan.limits or {})
    return limits, plan.code


async def usage_total(db: AsyncSession, org_id: str, metric: str,
                      period: str | None = None) -> int:
    period = period or current_period()
    total = await db.scalar(
        select(func.coalesce(func.sum(UsageRecord.quantity), 0)).where(
            UsageRecord.organization_id == org_id,
            UsageRecord.metric == metric,
            UsageRecord.period == period,
        )
    )
    return int(total or 0)


async def check_and_consume(
    db: AsyncSession,
    org_id: str,
    metric: str,
    amount: int = 1,
    *,
    enforce: bool = True,
) -> dict:
    """Check plan limit and record usage. Raises AppError(402) when exceeded."""
    limits, plan_code = await get_plan_limits(db, org_id)
    limit = limits.get(metric)
    used = await usage_total(db, org_id, metric)

    if enforce and limit is not None and limit >= 0 and used + amount > int(limit):
        raise AppError(
            402,
            f"Plan limit reached for '{metric}' ({used}/{limit} this month, "
            f"plan={plan_code}). Upgrade your plan to continue.",
            type_="plan-limit-reached",
            title="Plan Limit Reached",
            extra={"metric": metric, "used": used, "limit": limit, "plan": plan_code},
        )

    db.add(UsageRecord(
        id=_uuid(), organization_id=org_id, metric=metric,
        quantity=amount, period=current_period(),
        recorded_at=datetime.now(timezone.utc),
    ))
    await db.flush()
    return {"used": used + amount, "limit": limit, "plan": plan_code}


def _uuid() -> str:
    import uuid

    return str(uuid.uuid4())


async def usage_report(db: AsyncSession, org_id: str) -> dict:
    limits, plan_code = await get_plan_limits(db, org_id)
    metrics = ["ai_tokens_month", "agent_runs_month", "api_calls", "storage_mb", "seats"]
    period = current_period()
    out: dict = {"plan": plan_code, "period": period, "metrics": {}}
    for m in metrics:
        used = await usage_total(db, org_id, m, period)
        limit = limits.get(m)
        out["metrics"][m] = {
            "used": used,
            "limit": limit,
            "remaining": None if limit is None else max(int(limit) - used, 0),
        }
    return out
