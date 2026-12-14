"""Social media API — AI caption + hashtags → approval → publish."""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.models.social import SocialPost
from app.models.work import Approval
from app.modules.social import (
    PLATFORMS,
    generate_caption,
    platform_status,
    publish_and_store,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/social", tags=["social"])

CreateDep = Annotated[CurrentUser, Depends(require_permission("social.create"))]
PublishDep = Annotated[CurrentUser, Depends(require_permission("social.publish"))]


class CreatePostIn(BaseModel):
    topic: str = Field(min_length=3, max_length=2000)
    platforms: list[str] = Field(default_factory=lambda: ["facebook"])
    language: str = Field(default="en")
    caption: str | None = Field(default=None, max_length=2000)
    image_url: str | None = Field(default=None, max_length=1000)
    publish_at: str | None = Field(
        default=None, description="ISO datetime — approved post publishes then")


def _post_dict(p: SocialPost) -> dict:
    approval_status = None
    return {
        "id": p.id, "topic": p.topic, "language": p.language,
        "platforms": p.platforms or [], "caption": p.caption,
        "hashtags": p.hashtags or [], "image_url": p.image_url,
        "status": p.status, "approval_id": p.approval_id,
        "approval_status": approval_status,
        "results": p.results or {}, "error": p.error,
        "publish_at": p.publish_at.isoformat() if p.publish_at else None,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "published_at": p.published_at.isoformat() if p.published_at else None,
    }


@router.get("/platforms")
async def get_platforms(ctx: CreateDep) -> dict:
    """Credential status per platform — honest configured/not_configured."""
    return platform_status()


@router.post("/posts")
async def create_post(body: CreatePostIn, ctx: CreateDep, db: DbSession) -> dict:
    platforms = [p.strip().lower() for p in body.platforms if p.strip()]
    if not platforms:
        raise ValidationFailed("Kam se kam ek platform chunein.")
    bad = [p for p in platforms if p not in PLATFORMS]
    if bad:
        raise ValidationFailed(f"Unsupported platform(s): {', '.join(bad)}")
    if body.language not in ("en", "roman_ur"):
        raise ValidationFailed("Language must be 'en' or 'roman_ur'.")

    # AI caption + trending-style hashtags (template fallback if LLM down)
    from app.modules.agents.orchestrator import ToolContext
    from app.modules.social import create_post_with_approval

    when = None
    if body.publish_at:
        from datetime import datetime

        try:
            when = datetime.fromisoformat(body.publish_at.replace("Z", "+00:00"))
        except ValueError:
            raise ValidationFailed("publish_at ISO datetime hona chahiye.")

    tctx = ToolContext(db=db, org_id=ctx.org_id, user_id=ctx.user_id, role=ctx.role)
    post, approval, src = await create_post_with_approval(
        tctx,
        topic=body.topic,
        platforms=platforms,
        language=body.language,
        caption=body.caption,
        image_url=body.image_url,
        publish_at=when,
    )
    await record_audit(
        db, organization_id=ctx.org_id, action="social.create",
        actor_user_id=ctx.user_id, entity="social_post", entity_id=post.id,
        detail={"topic": post.topic, "platforms": platforms,
                "generated_by": src},
    )
    await db.commit()
    await db.refresh(post)
    return _post_dict(post)


@router.get("/posts")
async def list_posts(ctx: CreateDep, db: DbSession,
                     limit: int = 50) -> list[dict]:
    rows = (await db.scalars(
        select(SocialPost)
        .where(SocialPost.organization_id == ctx.org_id)
        .order_by(SocialPost.created_at.desc())
        .limit(limit)
    )).all()
    return [_post_dict(p) for p in rows]


@router.get("/posts/{post_id}")
async def get_post(post_id: str, ctx: CreateDep, db: DbSession) -> dict:
    p = await db.scalar(select(SocialPost).where(
        SocialPost.id == post_id,
        SocialPost.organization_id == ctx.org_id,
    ))
    if not p:
        raise NotFound("Social post")
    out = _post_dict(p)
    if p.approval_id:
        a = await db.get(Approval, p.approval_id)
        out["approval_status"] = a.status if a else None
    return out


@router.post("/posts/{post_id}/regenerate")
async def regenerate(post_id: str, ctx: CreateDep, db: DbSession) -> dict:
    """New AI caption + hashtags (only before the post went out)."""
    p = await db.scalar(select(SocialPost).where(
        SocialPost.id == post_id,
        SocialPost.organization_id == ctx.org_id,
    ))
    if not p:
        raise NotFound("Social post")
    if p.status == "published":
        raise Conflict("Post already published — caption cannot change.")

    gen = await generate_caption(p.topic, p.language)
    p.caption = gen["caption"]
    p.hashtags = gen["hashtags"]

    # keep the pending approval payload in sync so approvers see the new text
    if p.approval_id:
        a = await db.get(Approval, p.approval_id)
        if a and a.status == "pending":
            import json
            payload = json.loads(a.payload) if a.payload else {}
            payload["caption"] = p.caption
            payload["hashtags"] = p.hashtags
            a.payload = json.dumps(payload, ensure_ascii=False, default=str)

    await record_audit(
        db, organization_id=ctx.org_id, action="social.regenerate",
        actor_user_id=ctx.user_id, entity="social_post", entity_id=p.id,
        detail={"generated_by": gen.get("generated_by")},
    )
    await db.commit()
    await db.refresh(p)
    return _post_dict(p)


@router.post("/posts/{post_id}/publish")
async def publish(post_id: str, ctx: PublishDep, db: DbSession) -> dict:
    """Manual publish/retry — only once the approval says 'approved'."""
    p = await db.scalar(select(SocialPost).where(
        SocialPost.id == post_id,
        SocialPost.organization_id == ctx.org_id,
    ))
    if not p:
        raise NotFound("Social post")
    if p.status == "published":
        raise Conflict("Already published.")
    a = await db.get(Approval, p.approval_id) if p.approval_id else None
    if not a or a.status != "approved":
        raise Conflict("Approval pending — Approvals Center me manzoori "
                       "ka intezaar hai.")

    out = await publish_and_store(db, p)
    await record_audit(
        db, organization_id=ctx.org_id, action="social.publish",
        actor_user_id=ctx.user_id, entity="social_post", entity_id=p.id,
        detail={"status": out["status"], "results": out["results"]},
    )
    await db.commit()
    await db.refresh(p)
    return _post_dict(p)


@router.post("/posts/{post_id}/analytics")
async def post_analytics(post_id: str, ctx: CreateDep, db: DbSession) -> dict:
    """Fetch live engagement metrics for a published post (platform APIs)."""
    p = await db.scalar(select(SocialPost).where(
        SocialPost.id == post_id,
        SocialPost.organization_id == ctx.org_id,
    ))
    if not p:
        raise NotFound("Social post")
    if p.status != "published":
        raise Conflict("Sirf published post ki metrics hoti hain.")
    from app.modules.social import collect_analytics

    metrics = await collect_analytics(p)
    await record_audit(
        db, organization_id=ctx.org_id, action="social.analytics",
        actor_user_id=ctx.user_id, entity="social_post", entity_id=p.id,
        detail={k: v.get("status") for k, v in metrics.items()},
    )
    await db.commit()
    await db.refresh(p)
    return {"post_id": p.id, "metrics": metrics, "post": _post_dict(p)}


@router.get("/analytics")
async def analytics_summary(ctx: CreateDep, db: DbSession) -> dict:
    """Aggregate of STORED metrics — no network, honest totals."""
    rows = (await db.scalars(
        select(SocialPost).where(
            SocialPost.organization_id == ctx.org_id,
            SocialPost.status == "published",
        )
    )).all()
    totals: dict[str, dict] = {}
    posts_with_metrics = 0
    for p in rows:
        has_metrics = False
        for platform, res in (p.results or {}).items():
            m = (res or {}).get("metrics")
            if not m or m.get("status") != "ok":
                continue
            has_metrics = True
            t = totals.setdefault(platform, {
                "posts": 0, "likes": 0, "comments": 0, "retweets": 0,
                "replies": 0, "impressions": 0,
            })
            t["posts"] += 1
            for key in ("likes", "comments", "retweets", "replies",
                        "impressions"):
                t[key] += int(m.get(key) or 0)
        if has_metrics:
            posts_with_metrics += 1
    return {"published_posts": len(rows),
            "posts_with_metrics": posts_with_metrics,
            "totals": totals}
