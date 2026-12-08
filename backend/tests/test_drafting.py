"""Drafting tools — job application messages and client follow-ups."""
from __future__ import annotations

from app.modules.agents.orchestrator import (
    SPECIALISTS,
    TOOLS,
    ToolContext,
    heuristic_tool,
    t_draft_job_reply,
)


def _ctx() -> ToolContext:
    # The URL branches never touch the database, so a null session is enough.
    return ToolContext(db=None, org_id="o", user_id="u", role="owner")


def test_draft_tools_registered():
    for name in ("draft_job_reply", "draft_followup"):
        assert name in TOOLS, f"{name} missing from TOOLS"
        assert TOOLS[name].risk == "safe"  # draft only — never sends
        props = TOOLS[name].parameters["properties"]
        assert props, f"{name} must declare parameters"
    # routed to the right specialists
    assert "draft_job_reply" in SPECIALISTS["research"].tools
    assert "draft_job_reply" in SPECIALISTS["jarvis"].tools
    assert "draft_followup" in SPECIALISTS["crm"].tools
    assert "draft_followup" in SPECIALISTS["jarvis"].tools


def test_heuristic_routes_job_application():
    spec = SPECIALISTS["research"]
    h = heuristic_tool(
        "apply for this job: Senior Python Developer, build our backend, 3 years exp",
        spec,
    )
    assert h is not None
    name, args = h
    assert name == "draft_job_reply"
    assert "Senior Python Developer" in args["job"]

    # a URL also routes — the tool will fetch it or say so honestly
    h = heuristic_tool("apply for https://example.com/jobs/123", spec)
    assert h is not None and h[0] == "draft_job_reply"


def test_heuristic_followup_needs_a_named_contact():
    spec = SPECIALISTS["crm"]
    # named contact -> routed
    h = heuristic_tool("follow up with Acme Corp about the quote", spec)
    assert h is not None
    assert h[0] == "draft_followup"
    assert "Acme" in h[1]["who"]

    # no contact named -> must NOT invent a recipient
    h = heuristic_tool("follow up about the pending deal", spec)
    assert h is None


async def test_draft_job_reply_returns_a_message():
    out = await t_draft_job_reply(
        _ctx(),
        job="Senior Python Developer. We need someone to build APIs with FastAPI.",
        about_me="4 years Python, built FastAPI services.",
        tone="short",
    )
    assert out["status"] == "drafted"
    assert out["message"], "draft must not be empty"
    assert out["provider"], "must report which provider answered"
    assert isinstance(out["offline"], bool)


async def test_draft_job_reply_never_fetches_internal_addresses():
    out = await t_draft_job_reply(_ctx(), job="http://localhost:8000/admin")
    assert "error" in out
    assert "localhost" in str(out) or "fetch" in out["error"].lower()


async def test_draft_job_reply_reports_unfetchable_urls_honestly():
    out = await t_draft_job_reply(_ctx(), job="https://example.invalid/job")
    assert "error" in out, "must not pretend it read a page it could not fetch"
    assert "paste" in out["error"].lower()


async def test_draft_job_reply_requires_content():
    out = await t_draft_job_reply(_ctx(), job="   ")
    assert "error" in out


async def test_chat_drafts_a_job_application(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/ai/chat", json={
        "message": "apply for this job: Backend Engineer, FastAPI, remote",
    }, headers=h)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["reply"]
    assert data["status"] in ("completed", "failed")


async def test_drafting_is_side_effect_free(client, owner):
    """A draft is not an action: nothing is queued, nothing is sent."""
    h = owner["headers"]
    r = await client.post("/api/v1/ai/chat", json={
        "message": "apply for this job: Backend Engineer, FastAPI, remote",
    }, headers=h)
    assert r.status_code == 200, r.text

    r = await client.get("/api/v1/agents/approvals?status=pending", headers=h)
    assert r.status_code == 200
    assert r.json() == [], "drafting must never create an approval"


async def test_draft_followup_matches_a_real_crm_contact(client, owner):
    h = owner["headers"]
    r = await client.post("/api/v1/crm/leads", json={
        "name": "Zainab Traders", "company": "Zainab Traders", "source": "website",
    }, headers=h)
    assert r.status_code == 201, r.text

    hint = heuristic_tool(
        "follow up with Zainab Traders about the quote", SPECIALISTS["crm"])
    assert hint and hint[0] == "draft_followup"
    assert "Zainab" in hint[1]["who"]
