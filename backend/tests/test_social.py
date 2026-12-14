"""Social media posts — caption parsing, honest status, approval → publish flow.

No network and no LLM in these tests: caption comes from the user (or the
template fallback) and missing credentials must surface as `not_configured`.
"""
from __future__ import annotations

from app.modules.social import (
    _extract_json,
    _fallback_caption,
    compose_text,
    overall_status,
    platform_status,
)


# ── caption parsing / fallback ──────────────────────────────────────────

def test_extract_json_plain():
    pkg = _extract_json('{"caption": "Hello", "hashtags": ["a"]}')
    assert pkg["caption"] == "Hello"
    assert pkg["hashtags"] == ["a"]


def test_extract_json_from_code_fence():
    raw = 'Sure!\n```json\n{"caption": "Hi", "hashtags": ["x", "y"]}\n```'
    pkg = _extract_json(raw)
    assert pkg["hashtags"] == ["x", "y"]


def test_extract_json_rejects_non_json():
    try:
        _extract_json("I cannot do that")
    except ValueError as exc:
        assert "no JSON object" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_fallback_caption_has_caption_and_tags():
    pkg = _fallback_caption("Naya product launch in Karachi")
    assert pkg["caption"]
    assert len(pkg["hashtags"]) >= 3
    assert all(not h.startswith("#") for h in pkg["hashtags"])


def test_compose_text_joins_caption_and_hashtags():
    text = compose_text("Big news!", ["launch", "karachi"])
    assert text.startswith("Big news!")
    assert "#launch" in text and "#karachi" in text


# ── honest aggregate status ─────────────────────────────────────────────

def test_overall_status_all_published():
    r = {"facebook": {"status": "published"}, "x": {"status": "published"}}
    assert overall_status(r) == "published"


def test_overall_status_not_configured_when_nothing_went_out():
    r = {"facebook": {"status": "not_configured"}, "x": {"status": "not_configured"}}
    assert overall_status(r) == "not_configured"


def test_overall_status_failed_beats_not_configured():
    r = {"facebook": {"status": "failed"}, "x": {"status": "not_configured"}}
    assert overall_status(r) == "failed"


def test_overall_status_partial_counts_as_published():
    r = {"facebook": {"status": "published"}, "x": {"status": "failed"}}
    assert overall_status(r) == "published"


def test_platform_status_is_honest_without_credentials():
    st = platform_status()
    assert set(st) == {"facebook", "instagram", "x", "linkedin"}
    # No credentials in test env → every platform must say not_configured.
    assert all(v["configured"] is False for v in st.values())
    assert all(v["hint"] for v in st.values())


# ── API flow: create → approval → publish (honest outcome) ─────────────

async def test_create_post_requires_platforms(client, owner):
    resp = await client.post("/api/v1/social/posts", json={
        "topic": "Launch day", "platforms": [],
    }, headers=owner["headers"])
    assert resp.status_code == 422


async def test_create_post_rejects_unknown_platform(client, owner):
    resp = await client.post("/api/v1/social/posts", json={
        "topic": "Launch day", "platforms": ["snapchat"],
    }, headers=owner["headers"])
    assert resp.status_code == 422
    assert "snapchat" in resp.text


async def test_create_post_with_caption_skips_llm(client, owner):
    resp = await client.post("/api/v1/social/posts", json={
        "topic": "Quarterly update",
        "platforms": ["facebook"],
        "language": "roman_ur",
        "caption": "Aaj hamari nayi service launch hui — feedback dein!",
    }, headers=owner["headers"])
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "pending_approval"
    assert data["approval_id"]
    assert "launch" in data["caption"].lower()
    assert data["hashtags"]               # template hashtags still attached
    assert data["results"] == {}


async def test_pending_post_cannot_publish_early(client, owner):
    created = await client.post("/api/v1/social/posts", json={
        "topic": "Early bird", "platforms": ["facebook"],
        "caption": "Early bird post",
    }, headers=owner["headers"])
    post_id = created.json()["id"]

    resp = await client.post(f"/api/v1/social/posts/{post_id}/publish",
                             headers=owner["headers"])
    assert resp.status_code == 409      # approval still pending


async def test_approval_then_publish_reports_not_configured(client, owner):
    created = await client.post("/api/v1/social/posts", json={
        "topic": "Honesty check", "platforms": ["facebook"],
        "caption": "Testing the approval flow",
    }, headers=owner["headers"])
    data = created.json()
    post_id, approval_id = data["id"], data["approval_id"]
    assert approval_id

    # Approve — the hook publishes automatically (no credentials → honest
    # not_configured, never a fake "published").
    resp = await client.post(f"/api/v1/agents/approvals/{approval_id}/decide",
                             json={"decision": "approved"},
                             headers=owner["headers"])
    assert resp.status_code == 200, resp.text
    assert "social_not_configured" in (resp.json().get("executed") or "")

    after = (await client.get(f"/api/v1/social/posts/{post_id}",
                              headers=owner["headers"])).json()
    assert after["status"] == "not_configured"
    assert after["approval_status"] == "approved"
    fb = after["results"]["facebook"]
    assert fb["status"] == "not_configured"
    assert "FACEBOOK_PAGE_TOKEN" in fb["detail"]   # tells user what is missing
    assert after["published_at"] is None           # nothing went out


async def test_rejected_post_never_publishes(client, owner):
    created = await client.post("/api/v1/social/posts", json={
        "topic": "Rejected idea", "platforms": ["facebook"],
        "caption": "Should not go out",
    }, headers=owner["headers"])
    data = created.json()

    resp = await client.post(
        f"/api/v1/agents/approvals/{data['approval_id']}/decide",
        json={"decision": "rejected", "reason": "not on brand"},
        headers=owner["headers"])
    assert resp.status_code == 200
    assert resp.json().get("executed") in (None, "")

    after = (await client.get(f"/api/v1/social/posts/{data['id']}",
                              headers=owner["headers"])).json()
    assert after["status"] == "pending_approval"   # never published
    assert after["results"] == {}


async def test_regenerate_updates_caption_and_pending_payload(client, owner):
    created = await client.post("/api/v1/social/posts", json={
        "topic": "Fresh angle", "platforms": ["facebook"],
        "caption": "Old caption",
    }, headers=owner["headers"])
    data = created.json()

    resp = await client.post(f"/api/v1/social/posts/{data['id']}/regenerate",
                             headers=owner["headers"])
    assert resp.status_code == 200, resp.text
    new = resp.json()
    assert new["caption"] != "Old caption" or new["hashtags"]
    assert new["status"] == "pending_approval"

    # the pending approval payload must carry the NEW text for approvers
    approvals = (await client.get("/api/v1/agents/approvals",
                                  headers=owner["headers"])).json()
    mine = next(a for a in approvals if a["id"] == data["approval_id"])
    assert mine["payload"]["caption"] == new["caption"]


async def test_platforms_endpoint_lists_hints(client, owner):
    resp = await client.get("/api/v1/social/platforms", headers=owner["headers"])
    assert resp.status_code == 200
    data = resp.json()
    assert data["facebook"]["configured"] is False
    assert ".env" in data["facebook"]["hint"]


# ── LinkedIn (4th platform) ─────────────────────────────────────────────

async def test_linkedin_publisher_honest_without_token():
    from app.modules.social import _linkedin

    out = await _linkedin("hello world", None)
    assert out["status"] == "not_configured"
    assert "LINKEDIN_ACCESS_TOKEN" in out["detail"]


def test_heuristic_routes_linkedin_post_to_social_tool():
    """'linkedin post banao' = post, NOT a job-application draft."""
    from app.modules.agents.orchestrator import SPECIALISTS, heuristic_tool

    got = heuristic_tool("linkedin post banao hamari nayi service ke baare mein",
                         SPECIALISTS["jarvis"])
    assert got is not None
    name, args = got
    assert name == "create_social_post"
    assert args["platforms"] == ["linkedin"]


def test_heuristic_still_catches_job_posts():
    """Job wording must keep going to the job tool."""
    from app.modules.agents.orchestrator import SPECIALISTS, heuristic_tool

    got = heuristic_tool("apply for this job: senior engineer at ACME",
                         SPECIALISTS["research"])
    assert got is not None
    assert got[0] == "draft_job_reply"
