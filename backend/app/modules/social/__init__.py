"""Social media publishing — AI caption + hashtags, then real posts.

Platforms: facebook (Page feed), instagram (Graph API, needs image URL),
x (API v2 tweets). Missing credentials return `not_configured` — the
platform NEVER claims a post went out when it did not.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from app.core.config import settings
from app.modules.ai.providers import complete_with_fallback

logger = logging.getLogger(__name__)

PLATFORMS: dict[str, str] = {
    "facebook": "Facebook Page",
    "instagram": "Instagram",
    "x": "X (Twitter)",
    "linkedin": "LinkedIn",
}

LANG_INSTRUCTIONS = {
    "en": "Write the caption in English.",
    "roman_ur": "Write the caption in Roman Urdu (Urdu words, English letters, "
                "the way Pakistanis type on social media).",
}

_CAPTION_PROMPT = """You are a social media manager. Write ONE post caption for the topic below.
Rules:
- {lang_instruction}
- 2-4 engaging sentences, max 60 words, no quotation marks around the caption.
- End with a light call to action (follow/comment/share).
- Then 8 popular, trending-style hashtags that fit the topic (mix broad + niche).
- Never invent statistics, prices or offers.
- Output ONLY this JSON: {{"caption": "...", "hashtags": ["tag1", ...]}}"""


def _extract_json(raw: str) -> dict:
    """Pull the first JSON object out of a model reply (handles ``` fences)."""
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw.strip(), flags=re.MULTILINE)
    start = text.find("{")
    if start == -1:
        raise ValueError(f"no JSON object in model reply: {raw[:200]!r}")
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise ValueError("unterminated JSON object in model reply")


def _fallback_caption(topic: str) -> dict:
    """Deterministic caption when the LLM is unreachable — never blocks."""
    words = [w for w in re.findall(r"[A-Za-z0-9]{3,}", topic) if w.lower() not in
             ("the", "and", "for", "with", "your", "post", "banao", "karo")]
    tags = [w.lower() for w in words[:4]] + ["trending", "viral", "socialmedia"]
    seen, hashtags = set(), []
    for t in tags:
        if t not in seen:
            seen.add(t)
            hashtags.append(t)
    return {
        "caption": f"{topic.strip()}\n\nWhat do you think? Tell us in the "
                   f"comments — and follow for more!",
        "hashtags": hashtags[:8],
    }


async def generate_caption(topic: str, language: str = "en",
                           provider: str | None = None) -> dict:
    """LLM caption + trending-style hashtags; template fallback on failure."""
    lang_instruction = LANG_INSTRUCTIONS.get(language, LANG_INSTRUCTIONS["en"])
    messages = [{"role": "user", "content": _CAPTION_PROMPT.format(
        lang_instruction=lang_instruction, topic=topic[:400]) +
        f"\n\nTopic: {topic[:400]}"}]
    try:
        result = await complete_with_fallback(
            messages, provider=provider, temperature=0.7, max_tokens=400,
            timeout=120.0,
        )
        if not result.fallback and (result.text or "").strip():
            pkg = _extract_json(result.text)
            caption = str(pkg.get("caption") or "").strip()
            hashtags = [str(h).lstrip("#").strip().lower()
                        for h in (pkg.get("hashtags") or []) if str(h).strip()]
            # Language safety net — chhota model Roman Urdu ki jagah
            # Urdu/Arabic script me caption likh sakta hai (live me hua).
            from app.modules.ai.language import (
                ensure_language,
                needs_language_fix,
            )

            if caption and needs_language_fix(caption, language):
                fixed = await ensure_language(caption, language)
                caption = fixed or ""     # fix nahi hua -> template fallback
            if language in ("roman_ur", "en"):
                # Roman Urdu/English hashtags sirf English letters me.
                hashtags = [h for h in hashtags if h.isascii()]
            if caption and hashtags:
                return {"caption": caption[:1000], "hashtags": hashtags[:8],
                        "generated_by": result.provider}
    except Exception as exc:  # noqa: BLE001 — caption must never crash create
        logger.warning("caption generation failed (%s) — template fallback", exc)
    fb = _fallback_caption(topic)
    fb["generated_by"] = "template_fallback"
    return fb


def compose_text(caption: str, hashtags: list[str]) -> str:
    """Caption + hashtags as the message that goes to the platform."""
    tags = " ".join(f"#{h.lstrip('#')}" for h in hashtags if h)
    text = caption.strip()
    return f"{text}\n\n{tags}".strip()


# --------------------------------------------------------------- publishers

def platform_status() -> dict[str, dict[str, Any]]:
    """Which platforms have credentials — for the UI banner (honest)."""
    missing = {
        "facebook": "Set FACEBOOK_PAGE_ID + FACEBOOK_PAGE_TOKEN in backend/.env "
                    "(Meta for Developers → your app → Page access token).",
        "instagram": "Set INSTAGRAM_USER_ID + INSTAGRAM_ACCESS_TOKEN in "
                     "backend/.env (Graph API business account).",
        "x": "Set X_BEARER_TOKEN in backend/.env (X developer portal → "
             "OAuth2 user context).",
        "linkedin": "Set LINKEDIN_ACCESS_TOKEN in backend/.env (LinkedIn "
                    "developer app → OAuth2 with w_member_social scope; "
                    "LINKEDIN_AUTHOR_URN optional, auto-resolved).",
    }
    have = {
        "facebook": bool(settings.facebook_page_id and settings.facebook_page_token),
        "instagram": bool(settings.instagram_user_id and settings.instagram_access_token),
        "x": bool(settings.x_bearer_token),
        "linkedin": bool(settings.linkedin_access_token),
    }
    return {
        p: {"label": PLATFORMS[p], "configured": have[p],
            "hint": "" if have[p] else missing[p]}
        for p in PLATFORMS
    }


async def _facebook(text: str, image_url: str | None) -> dict:
    if not (settings.facebook_page_id and settings.facebook_page_token):
        return {"status": "not_configured",
                "detail": platform_status()["facebook"]["hint"]}
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(
            f"https://graph.facebook.com/v21.0/{settings.facebook_page_id}/feed",
            data={"message": text, "access_token": settings.facebook_page_token},
        )
    data = r.json()
    if r.status_code != 200 or "id" not in data:
        msg = str((data.get("error") or {}).get("message") or r.text)[:300]
        return {"status": "failed", "detail": f"Facebook API: {msg}"}
    page_id, _, post_id = data["id"].partition("_")
    return {"status": "published", "detail": data["id"],
            "url": f"https://www.facebook.com/{page_id}/posts/{post_id}"}


async def _instagram(text: str, image_url: str | None) -> dict:
    if not (settings.instagram_user_id and settings.instagram_access_token):
        return {"status": "not_configured",
                "detail": platform_status()["instagram"]["hint"]}
    if not image_url:
        # Graph API can post text-only nowhere — it always needs media.
        return {"status": "not_configured",
                "detail": "Instagram Graph API needs a PUBLIC image URL for the "
                          "post — add one when creating the post."}
    token = settings.instagram_access_token
    uid = settings.instagram_user_id
    async with httpx.AsyncClient(timeout=25) as client:
        r1 = await client.post(f"https://graph.facebook.com/v21.0/{uid}/media",
                               data={"image_url": image_url, "caption": text,
                                     "access_token": token})
        d1 = r1.json()
        if r1.status_code != 200 or "id" not in d1:
            msg = str((d1.get("error") or {}).get("message") or r1.text)[:300]
            return {"status": "failed", "detail": f"Instagram container: {msg}"}
        r2 = await client.post(
            f"https://graph.facebook.com/v21.0/{uid}/media_publish",
            data={"creation_id": d1["id"], "access_token": token})
        d2 = r2.json()
        if r2.status_code != 200 or "id" not in d2:
            msg = str((d2.get("error") or {}).get("message") or r2.text)[:300]
            return {"status": "failed", "detail": f"Instagram publish: {msg}"}
        r3 = await client.get(
            f"https://graph.facebook.com/v21.0/{d2['id']}",
            params={"fields": "permalink", "access_token": token})
        permalink = (r3.json() or {}).get("permalink") or ""
    return {"status": "published", "detail": d2["id"], "url": permalink}


async def _x(text: str, image_url: str | None) -> dict:
    if not settings.x_bearer_token:
        return {"status": "not_configured", "detail": platform_status()["x"]["hint"]}
    async with httpx.AsyncClient(timeout=20) as client:
        r = await client.post(
            "https://api.twitter.com/2/tweets",
            json={"text": text[:280]},
            headers={"Authorization": f"Bearer {settings.x_bearer_token}"},
        )
    data = r.json()
    if r.status_code != 200 or "data" not in data:
        msg = str((data.get("error") or data.get("errors") or r.text))[:300]
        return {"status": "failed", "detail": f"X API: {msg}"}
    tweet_id = data["data"].get("id", "")
    return {"status": "published", "detail": tweet_id,
            "url": f"https://x.com/i/web/status/{tweet_id}"}


async def _linkedin(text: str, image_url: str | None) -> dict:
    """LinkedIn ugcPosts share (member profile). Text-only, PUBLIC."""
    if not settings.linkedin_access_token:
        return {"status": "not_configured",
                "detail": platform_status()["linkedin"]["hint"]}
    token = settings.linkedin_access_token
    headers = {"Authorization": f"Bearer {token}",
               "X-Restli-Protocol-Version": "2.0.0",
               "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            author = settings.linkedin_author_urn
            if not author:
                # token se khud apna person URN dhoond lo
                ri = await client.get("https://api.linkedin.com/v2/userinfo",
                                      headers={"Authorization": f"Bearer {token}"})
                sub = (ri.json() or {}).get("sub") if ri.status_code == 200 else None
                if not sub:
                    return {"status": "not_configured",
                            "detail": "LinkedIn token se profile resolve nahi "
                                      "hui — LINKEDIN_AUTHOR_URN "
                                      "(urn:li:person:...) .env me daalein."}
                author = f"urn:li:person:{sub}"
            r = await client.post(
                "https://api.linkedin.com/v2/ugcPosts",
                json={
                    "author": author,
                    "lifecycleState": "PUBLISHED",
                    "specificContent": {
                        "com.linkedin.ugc.ShareContent": {
                            "shareCommentary": {"text": text[:3000]},
                            "shareMediaCategory": "NONE",
                        }
                    },
                    "visibility": {
                        "com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
                },
                headers=headers,
            )
    except httpx.HTTPError as exc:
        return {"status": "failed", "detail": f"LinkedIn unreachable: {exc}"}
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code not in (200, 201) or "id" not in data:
        msg = str(data.get("message") or data.get("status") or r.text)[:300]
        return {"status": "failed", "detail": f"LinkedIn API {r.status_code}: {msg}"}
    urn = data["id"]
    return {"status": "published", "detail": urn,
            "url": f"https://www.linkedin.com/feed/update/{urn}/"}


_PUBLISHERS = {"facebook": _facebook, "instagram": _instagram,
               "x": _x, "linkedin": _linkedin}


async def publish_platforms(platforms: list[str], text: str,
                            image_url: str | None = None) -> dict:
    """Publish to each platform; per-platform truth in the results dict."""
    results: dict[str, dict] = {}
    for p in platforms:
        fn = _PUBLISHERS.get(p)
        if not fn:
            results[p] = {"status": "failed", "detail": f"unknown platform {p}"}
            continue
        try:
            results[p] = await fn(text, image_url)
        except Exception as exc:  # noqa: BLE001 — one platform must not kill others
            results[p] = {"status": "failed", "detail": f"{type(exc).__name__}: {exc}"}
    return results


def overall_status(results: dict) -> str:
    """published | not_configured | failed — honest aggregate of results."""
    statuses = [r.get("status") for r in results.values()]
    if statuses and all(s == "published" for s in statuses):
        return "published"
    if "published" in statuses:
        return "published"          # partial — per-platform detail explains
    if "failed" in statuses:
        return "failed"
    if "not_configured" in statuses:
        return "not_configured"
    return "failed"


async def publish_and_store(db, post) -> dict:
    """Publish a SocialPost to its platforms and persist the honest outcome.

    Used by BOTH the approval hook (auto-publish) and the manual retry
    endpoint — one code path, one truth.
    """
    from datetime import datetime, timezone

    text = compose_text(post.caption or "", post.hashtags or [])
    results = await publish_platforms(post.platforms or [], text, post.image_url)
    post.results = results
    post.status = overall_status(results)
    if post.status == "published":
        post.published_at = datetime.now(timezone.utc)
        post.error = None
    else:
        post.error = "; ".join(
            f"{p}: {r.get('detail', '')}"
            for p, r in results.items() if r.get("status") != "published"
        )[:500]
    await db.flush()
    return {"status": post.status, "results": results}


async def create_post_with_approval(ctx, *, topic: str, platforms: list[str],
                                    language: str = "en",
                                    caption: str | None = None,
                                    image_url: str | None = None,
                                    publish_at=None):
    """AI caption (if none given) → SocialPost(pending) + Approval.

    Shared by the HTTP API and the agent/voice tool — one flow.
    Flushes only; the caller commits (API request or agent run).
    Returns (post, approval, generated_by).
    """
    import uuid as _uuid

    from app.models.social import SocialPost
    from app.modules.agents.orchestrator import request_approval

    if caption and caption.strip():
        text = caption.strip()[:2000]
        hashtags = _fallback_caption(topic)["hashtags"]
        src = "user"
    else:
        gen = await generate_caption(topic, language)
        text, hashtags, src = gen["caption"], gen["hashtags"], gen["generated_by"]

    post = SocialPost(
        id=str(_uuid.uuid4()),
        organization_id=ctx.org_id,
        created_by=ctx.user_id,
        topic=topic.strip(),
        language=language,
        platforms=platforms,
        caption=text,
        hashtags=hashtags,
        image_url=(image_url or "").strip() or None,
        status="pending_approval",
        publish_at=publish_at,
    )
    # Post must be visible BEFORE the approval step: in Authorized mode
    # request_approval auto-executes social_publish in this same session
    # and needs the row to exist (assisted mode: harmless early flush).
    ctx.db.add(post)
    await ctx.db.flush()
    approval = await request_approval(
        ctx,
        action="social_publish",
        target=f"social post: {post.topic[:80]}",
        payload={"post_id": post.id, "topic": post.topic,
                 "platforms": platforms, "caption": text, "hashtags": hashtags},
        risk_level="medium",
    )
    post.approval_id = approval.id
    return post, approval, src


async def publish_due_posts(limit: int = 10) -> int:
    """Scheduler hook — approved posts whose publish_at has arrived.

    Emergency stop halts everything (same honesty rule as workflows).
    Returns how many posts were pushed.
    """
    from datetime import datetime, timezone

    from sqlalchemy import select

    from app.core.audit import record_audit
    from app.core.database import SessionLocal
    from app.models.social import SocialPost
    from app.models.work import EmergencyStop

    now = datetime.now(timezone.utc)
    started = 0
    async with SessionLocal() as db:
        rows = (await db.scalars(
            select(SocialPost).where(
                SocialPost.status == "approved",
                SocialPost.publish_at.isnot(None),
                SocialPost.publish_at <= now,
            ).order_by(SocialPost.publish_at.asc()).limit(limit)
        )).all()
        for post in rows:
            stop = await db.get(EmergencyStop, post.organization_id)
            if stop and stop.active:
                logger.info("scheduled social publish skipped — emergency stop")
                continue
            try:
                await publish_and_store(db, post)
                await record_audit(
                    db, organization_id=post.organization_id,
                    action="social.publish_scheduled",
                    actor_user_id=post.created_by,
                    entity="social_post", entity_id=post.id,
                    detail={"status": post.status, "results": post.results},
                )
                await db.commit()
                started += 1
                logger.info("scheduled social post %s -> %s", post.id, post.status)
            except Exception:  # noqa: BLE001 — one bad post must not kill the loop
                logger.exception("scheduled social publish failed: %s", post.id)
                await db.rollback()
    return started


# ---------------------------------------------------------------- analytics

async def fetch_metrics(platform: str, ref: str) -> dict:
    """Engagement metrics for ONE published post — honest statuses.

    ok | not_configured | not_supported | failed — numbers come from the
    platform's own API; nothing is ever estimated or invented.
    """
    try:
        if platform == "facebook":
            if not (settings.facebook_page_id and settings.facebook_page_token):
                return {"status": "not_configured",
                        "detail": platform_status()["facebook"]["hint"]}
            async with httpx.AsyncClient(timeout=15) as client:
                r = await client.get(
                    f"https://graph.facebook.com/v21.0/{ref}",
                    params={"fields": "likes.summary(true),comments.summary(true)",
                            "access_token": settings.facebook_page_token})
            data = r.json()
            if r.status_code != 200:
                return {"status": "failed",
                        "detail": str((data.get("error") or {}).get("message")
                                      or r.text)[:300]}
            likes = ((data.get("likes") or {}).get("summary") or {}).get(
                "total_count", 0)
            comments = ((data.get("comments") or {}).get("summary") or {}).get(
                "total_count", 0)
            return {"status": "ok", "likes": likes, "comments": comments}

        if platform == "x":
            if not settings.x_bearer_token:
                return {"status": "not_configured",
                        "detail": platform_status()["x"]["hint"]}
            async with httpx.AsyncClient(timeout=15) as client:
                r = await client.get(
                    f"https://api.twitter.com/2/tweets/{ref}",
                    params={"tweet.fields": "public_metrics"},
                    headers={"Authorization":
                             f"Bearer {settings.x_bearer_token}"})
            data = r.json()
            if r.status_code != 200 or "data" not in data:
                return {"status": "failed", "detail": str(data)[:300]}
            pm = data["data"].get("public_metrics") or {}
            return {"status": "ok",
                    "likes": pm.get("like_count", 0),
                    "retweets": pm.get("retweet_count", 0),
                    "replies": pm.get("reply_count", 0),
                    "impressions": pm.get("impression_count", 0)}

        if platform == "instagram":
            return {"status": "not_configured",
                    "detail": "Instagram insights ke liye extra Graph API "
                              "permission chahiye (engagement metrics scope)."}
        if platform == "linkedin":
            return {"status": "not_supported",
                    "detail": "LinkedIn member post stats sirf Community "
                              "Metrics API se milte hain (org admin scope) — "
                              "abhi integrated nahi."}
        return {"status": "failed", "detail": f"unknown platform {platform}"}
    except httpx.HTTPError as exc:
        return {"status": "failed", "detail": f"unreachable: {exc}"}


async def collect_analytics(post) -> dict:
    """Fetch + store metrics for every platform this post went out on."""
    out: dict[str, dict] = {}
    for platform, res in (post.results or {}).items():
        if res.get("status") != "published":
            continue
        ref = str(res.get("detail") or "")
        if not ref:
            continue
        metrics = await fetch_metrics(platform, ref)
        from datetime import datetime, timezone
        metrics["fetched_at"] = datetime.now(timezone.utc).isoformat()
        res["metrics"] = metrics
        out[platform] = metrics
    return out
