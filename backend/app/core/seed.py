"""Seed data — subscription plans (idempotent)."""
from __future__ import annotations

import logging
import uuid

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.billing import Plan

logger = logging.getLogger(__name__)

PLANS = [
    {
        "code": "free", "name": "Free", "price_monthly": 0, "price_yearly": 0,
        "trial_days": 0, "sort_order": 0,
        "limits": {"seats": 3, "ai_tokens_month": 50_000, "workflows": 3,
                   "storage_mb": 256, "agent_runs_month": 20},
        "features": [
            "1 AI agent workspace (local model)",
            "Tasks & projects", "Basic CRM", "3 team members",
            "Community support",
        ],
    },
    {
        "code": "starter", "name": "Starter", "price_monthly": 19, "price_yearly": 190,
        "trial_days": 14, "sort_order": 1,
        "limits": {"seats": 10, "ai_tokens_month": 500_000, "workflows": 15,
                   "storage_mb": 5_120, "agent_runs_month": 200},
        "features": [
            "Everything in Free", "10 seats", "HR + attendance",
            "Invoices & quotations", "Email support",
        ],
    },
    {
        "code": "pro", "name": "Pro", "price_monthly": 49, "price_yearly": 490,
        "trial_days": 14, "sort_order": 2,
        "limits": {"seats": 50, "ai_tokens_month": 2_000_000, "workflows": 60,
                   "storage_mb": 25_600, "agent_runs_month": 1_000},
        "features": [
            "Everything in Starter", "Multi-agent orchestration",
            "Workflow builder", "Advanced analytics", "Priority support",
        ],
    },
    {
        "code": "business", "name": "Business", "price_monthly": 149, "price_yearly": 1490,
        "trial_days": 14, "sort_order": 3,
        "limits": {"seats": 250, "ai_tokens_month": 8_000_000, "workflows": 250,
                   "storage_mb": 102_400, "agent_runs_month": 5_000},
        "features": [
            "Everything in Pro", "250 seats", "Integrations (Google, Microsoft, Slack)",
            "Desktop computer-control agent", "SSO-ready", "Audit exports",
        ],
    },
    {
        "code": "enterprise", "name": "Enterprise", "price_monthly": 0, "price_yearly": 0,
        "trial_days": 0, "sort_order": 4,
        "limits": {"seats": 100_000, "ai_tokens_month": -1, "workflows": -1,
                   "storage_mb": -1, "agent_runs_month": -1},
        "features": [
            "Everything in Business", "Unlimited usage", "On-prem / VPC deployment",
            "Custom SLA & support", "License management", "Security review",
        ],
    },
]


async def ensure_seed_data() -> None:
    async with SessionLocal() as db:
        for spec in PLANS:
            existing = await db.scalar(select(Plan).where(Plan.code == spec["code"]))
            if existing:
                # keep limits/features fresh with product updates
                existing.limits = spec["limits"]
                existing.features = spec["features"]
                existing.name = spec["name"]
                existing.price_monthly = spec["price_monthly"]
                existing.price_yearly = spec["price_yearly"]
                continue
            db.add(Plan(
                id=str(uuid.uuid4()),
                code=spec["code"], name=spec["name"],
                price_monthly=spec["price_monthly"], price_yearly=spec["price_yearly"],
                trial_days=spec["trial_days"], limits=spec["limits"],
                features=spec["features"], sort_order=spec["sort_order"],
                is_active=True,
            ))
        await db.commit()
        logger.info("Plan catalog seeded (%d plans)", len(PLANS))
