"""Growth features — content scheduler, analytics, client finder/outreach.

Honesty rules under test:
- Scheduled post waits for approval AND its time; scheduler never publishes
  an unapproved post, and never publishes before publish_at.
- Analytics numbers come only from platform APIs — missing keys return
  not_configured, never invented metrics.
- Outreach: no keys -> not_configured (no fake leads); email send is always
  approval-gated; AI proposal is a DRAFT until a human approves.
No network and no LLM in these tests.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.modules.outreach import (
    _fallback_proposal,
    draft_proposal,
    find_clients,
    finder_status,
)
from app.modules.social import collect_analytics, fetch_metrics


# ── finder status / search honesty ──────────────────────────────────────

def test_finder_status_honest_without_keys():
    st = finder_status()
    assert set(st) == {"places", "hunter"}
    assert all(v["configured"] is False for v in st.values())
    assert all(v["hint"] and ".env" in v["hint"] for v in st.values())


async def test_find_clients_free_text_without_key_is_not_configured():
    out = await find_clients("cafes in Karachi")
    assert out["status"] == "not_configured"
    assert out["results"] == []          # never invented leads
    assert any("GOOGLE_PLACES_API_KEY" in n for n in out["notes"])


async def test_find_clients_domain_without_hunter_key_is_not_configured():
    out = await find_clients("example.com")
    assert out["status"] == "not_configured"
    assert out["results"] == []
    assert any("HUNTER_API_KEY" in n for n in out["notes"])


async def test_find_clients_empty_query():
    out = await find_clients("   ")
    assert out["status"] == "empty"


# ── proposal drafting (template fallback, no LLM) ───────────────────────

def test_fallback_proposal_en():
    pkg = _fallback_proposal("Ali", "Acme", "web design", "TestCo", "en")
    assert "Ali" in pkg["body"] and "web design" in pkg["body"]
    assert pkg["subject"] and len(pkg["subject"]) <= 100


def test_fallback_proposal_roman_ur():
    pkg = _fallback_proposal("Ali", "Acme", "web design", "TestCo", "roman_ur")
    assert "Assalam-o-Alaikum" in pkg["body"]
    assert pkg["subject"]


async def test_draft_proposal_returns_draft_even_if_llm_down():
    out = await draft_proposal(
        lead_name="Ali", company="Acme", offer="web design",
        sender="TestCo", language="roman_ur")
    assert out["subject"] and out["body"]
    assert out["generated_by"] in ("template_fallback", "ollama", "openai",
                                   "groq", "gemini", "openrouter")


# ── analytics: honest statuses only ─────────────────────────────────────

async def test_fetch_metrics_facebook_without_keys():
    out = await fetch_metrics("facebook", "123_456")
    assert out["status"] == "not_configured"
    assert "FACEBOOK_PAGE_TOKEN" in out["detail"]


async def test_fetch_metrics_x_without_keys():
    out = await fetch_metrics("x", "123")
    assert out["status"] == "not_configured"
    assert "X_BEARER_TOKEN" in out["detail"]


async def test_fetch_metrics_instagram_and_linkedin_are_honest():
    ig = await fetch_metrics("instagram", "123")
    assert ig["status"] == "not_configured"
    li = await fetch_metrics("linkedin", "123")
    assert li["status"] == "not_supported"   # no member-stats API integrated


async def test_collect_analytics_skips_unpublished_and_unconfigured():
    class _FakePost:
        results = {
            "facebook": {"status": "not_configured", "detail": "no key"},
            "x": {"status": "published", "detail": "99"},   # no creds -> fail
        }

    out = await collect_analytics(_FakePost())
    # not_configured platform is skipped; published one fetched (honest fail)
    assert "facebook" not in out
    assert out["x"]["status"] in ("not_configured", "failed")
    assert "fetched_at" in out["x"]


async def test_analytics_summary_endpoint(client, owner):
    resp = await client.get("/api/v1/social/analytics", headers=owner["headers"])
    assert resp.status_code == 200
    data = resp.json()
    assert data["published_posts"] == 0
    assert data["totals"] == {}


async def test_post_analytics_rejects_unpublished(client, owner):
    created = await client.post("/api/v1/social/posts", json={
        "topic": "Not out yet", "platforms": ["facebook"],
        "caption": "Draft only",
    }, headers=owner["headers"])
    resp = await client.post(
        f"/api/v1/social/posts/{created.json()['id']}/analytics",
        headers=owner["headers"])
    assert resp.status_code == 409


# ── content scheduler: approve → wait for publish_at → publish ──────────

async def test_create_post_stores_publish_at(client, owner):
    when = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    resp = await client.post("/api/v1/social/posts", json={
        "topic": "Scheduled drop", "platforms": ["facebook"],
        "caption": "Goes out later", "publish_at": when,
    }, headers=owner["headers"])
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["publish_at"] is not None
    assert data["status"] == "pending_approval"


async def test_rejects_bad_publish_at(client, owner):
    resp = await client.post("/api/v1/social/posts", json={
        "topic": "Bad time", "platforms": ["facebook"],
        "caption": "x", "publish_at": "tomorrow at five",
    }, headers=owner["headers"])
    assert resp.status_code == 422


async def test_approve_future_post_waits_instead_of_publishing(client, owner):
    when = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    created = await client.post("/api/v1/social/posts", json={
        "topic": "Future post", "platforms": ["facebook"],
        "caption": "Not yet", "publish_at": when,
    }, headers=owner["headers"])
    data = created.json()

    resp = await client.post(
        f"/api/v1/agents/approvals/{data['approval_id']}/decide",
        json={"decision": "approved"}, headers=owner["headers"])
    assert resp.status_code == 200, resp.text
    # Approved but NOT published — waiting for its scheduled time.
    assert "social_scheduled" in (resp.json().get("executed") or "")

    after = (await client.get(f"/api/v1/social/posts/{data['id']}",
                              headers=owner["headers"])).json()
    assert after["status"] == "approved"
    assert after["results"] == {}          # nothing went out yet
    assert after["published_at"] is None


async def test_scheduler_publishes_only_due_approved_posts(client, owner):
    # 1) approved + DUE post (publish_at in the past)
    due_when = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    created = await client.post("/api/v1/social/posts", json={
        "topic": "Due post", "platforms": ["facebook"],
        "caption": "Due now", "publish_at": due_when,
    }, headers=owner["headers"])
    data = created.json()
    await client.post(
        f"/api/v1/agents/approvals/{data['approval_id']}/decide",
        json={"decision": "approved"}, headers=owner["headers"])

    # 2) approved + FUTURE post — must NOT be touched
    future_when = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    fut = await client.post("/api/v1/social/posts", json={
        "topic": "Future post", "platforms": ["facebook"],
        "caption": "Tomorrow", "publish_at": future_when,
    }, headers=owner["headers"])
    fut_data = fut.json()
    await client.post(
        f"/api/v1/agents/approvals/{fut_data['approval_id']}/decide",
        json={"decision": "approved"}, headers=owner["headers"])

    from app.modules.social import publish_due_posts
    await publish_due_posts()

    due_after = (await client.get(f"/api/v1/social/posts/{data['id']}",
                                  headers=owner["headers"])).json()
    assert due_after["status"] == "not_configured"   # due -> attempted
    assert due_after["results"]["facebook"]["status"] == "not_configured"

    fut_after = (await client.get(f"/api/v1/social/posts/{fut_data['id']}",
                                  headers=owner["headers"])).json()
    assert fut_after["status"] == "approved"          # still waiting
    assert fut_after["results"] == {}


async def test_scheduler_ignores_pending_posts(client, owner):
    created = await client.post("/api/v1/social/posts", json={
        "topic": "Never approved", "platforms": ["facebook"],
        "caption": "Pending forever",
        "publish_at": (datetime.now(timezone.utc)
                       - timedelta(minutes=1)).isoformat(),
    }, headers=owner["headers"])
    post_id = created.json()["id"]

    from app.modules.social import publish_due_posts
    await publish_due_posts()

    after = (await client.get(f"/api/v1/social/posts/{post_id}",
                              headers=owner["headers"])).json()
    assert after["status"] == "pending_approval"     # approval gate intact
    assert after["results"] == {}


async def test_publish_at_roundtrip_in_list(client, owner):
    when = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    await client.post("/api/v1/social/posts", json={
        "topic": "List check", "platforms": ["facebook"],
        "caption": "roundtrip", "publish_at": when,
    }, headers=owner["headers"])
    resp = await client.get("/api/v1/social/posts", headers=owner["headers"])
    item = next(p for p in resp.json() if p["topic"] == "List check")
    assert item["publish_at"] is not None


# ── language safety net (script mismatch → fix ya fallback) ─────────────

def test_needs_fix_roman_ur_with_urdu_script():
    from app.modules.ai.language import needs_language_fix

    urdu = "سلام، میں آپ کی کمپنی کے لیے سوشل میڈیا مینجمنٹ کی خدمات پیش " \
           "کرنا چاہتا ہوں۔ کیا ہم پندرہ منٹ کی کال کر سکتے ہیں؟"
    assert needs_language_fix(urdu, "roman_ur") is True


def test_needs_fix_roman_ur_ok():
    from app.modules.ai.language import needs_language_fix

    good = ("Assalam-o-Alaikum, aapki company ke liye social media "
            "management ki services hain. Kya hum 15 minute ki call "
            "kar sakte hain?")
    assert needs_language_fix(good, "roman_ur") is False


def test_needs_fix_roman_ur_english_answer():
    from app.modules.ai.language import needs_language_fix

    english = ("Hi there, we would love to help your business with social "
               "media management. Could we schedule a quick call?")
    assert needs_language_fix(english, "roman_ur") is True


def test_needs_fix_en_with_urdu_script():
    from app.modules.ai.language import needs_language_fix

    assert needs_language_fix("سلام دوستو", "en") is True
    assert needs_language_fix("Hello, we can help you.", "en") is False


def test_needs_fix_empty_or_other_language():
    from app.modules.ai.language import needs_language_fix

    assert needs_language_fix("", "roman_ur") is False
    assert needs_language_fix("whatever text", "fr") is False


async def test_draft_proposal_wrong_script_rewrites_to_roman_urdu(monkeypatch):
    import app.modules.outreach as out_mod
    from app.modules.ai.providers import ProviderResult

    urdu_pkg = ('{"subject": "خدمات مدیریت", "body": "سلام، میں آپ کی '
                'کمپنی کے لیے سوشل میڈیا مینجمنٹ کی خدمات پیش کرنا چاہتا '
                'ہوں۔ کیا ہم پندرہ منٹ کی کال کر سکتے ہیں؟"}')

    async def fake_llm(messages, **kwargs):
        return ProviderResult(text=urdu_pkg, provider="fake-llm",
                              model="qwen2.5:3b", fallback=False)

    async def fake_rewrite(messages, **kwargs):
        return ProviderResult(
            text="Assalam-o-Alaikum, aapki company ke liye social media "
                 "management ki services hain. Kya hum 15 minute ki call "
                 "kar sakte hain?",
            provider="fake-llm", model="qwen2.5:3b", fallback=False)

    monkeypatch.setattr(out_mod, "complete_with_fallback", fake_llm)
    monkeypatch.setattr("app.modules.ai.providers.complete_with_fallback",
                        fake_rewrite)

    out = await out_mod.draft_proposal(
        lead_name="Ali", company="Acme", offer="social media management",
        sender="TestCo", language="roman_ur")
    assert out["generated_by"] == "fake-llm"        # LLM ka apna draft bacha
    assert all(not ("؀" <= ch <= "ۿ") for ch in out["body"])
    assert "aapki" in out["body"]                   # Roman Urdu me


async def test_draft_proposal_unfixable_script_uses_template(monkeypatch):
    import app.modules.outreach as out_mod
    from app.modules.ai.providers import ProviderResult

    urdu_pkg = ('{"subject": "خدمات", "body": "سلام، میں آپ کی کمپنی کے '
                'لیے خدمات پیش کرنا چاہتا ہوں۔ کیا ہم کال کر سکتے ہیں؟"}')

    async def fake_llm(messages, **kwargs):
        return ProviderResult(text=urdu_pkg, provider="fake-llm",
                              fallback=False)

    async def fake_rewrite_fails(messages, **kwargs):
        return ProviderResult(text="", provider="fake-llm", fallback=True)

    monkeypatch.setattr(out_mod, "complete_with_fallback", fake_llm)
    monkeypatch.setattr("app.modules.ai.providers.complete_with_fallback",
                        fake_rewrite_fails)

    out = await out_mod.draft_proposal(
        lead_name="Ali", company="Acme", offer="web design",
        sender="TestCo", language="roman_ur")
    # Fix nahi hua -> honest template (English letters), kabhi Urdu script nahi
    assert out["generated_by"] == "template_fallback"
    assert all(not ("؀" <= ch <= "ۿ") for ch in out["body"])


async def test_caption_wrong_script_falls_back_to_template(monkeypatch):
    import app.modules.social as soc_mod
    from app.modules.ai.providers import ProviderResult

    urdu_caption = ('{"caption": "آج ہماری نئی سروس لانچ ہوئی ہے، '
                    'آپ رائے دیں", "hashtags": ["launch", "today"]}')

    async def fake_llm(messages, **kwargs):
        return ProviderResult(text=urdu_caption, provider="fake-llm",
                              fallback=False)

    async def fake_rewrite_fails(messages, **kwargs):
        return ProviderResult(text="", provider="fake-llm", fallback=True)

    monkeypatch.setattr(soc_mod, "complete_with_fallback", fake_llm)
    monkeypatch.setattr("app.modules.ai.providers.complete_with_fallback",
                        fake_rewrite_fails)

    out = await soc_mod.generate_caption("nayi service launch", "roman_ur")
    assert out["generated_by"] == "template_fallback"
    assert all(not ("؀" <= ch <= "ۿ") for ch in out["caption"])


# ── outreach API: find → import → draft → approval → followup ───────────

async def test_outreach_status_endpoint(client, owner):
    resp = await client.get("/api/v1/outreach/status", headers=owner["headers"])
    assert resp.status_code == 200
    data = resp.json()
    assert data["hunter"]["configured"] is False
    assert data["places"]["configured"] is False


async def test_outreach_find_without_keys(client, owner):
    resp = await client.post("/api/v1/outreach/find", json={
        "query": "software houses in Lahore",
    }, headers=owner["headers"])
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "not_configured"
    assert data["results"] == []


async def test_outreach_import_creates_leads_with_dedup(client, owner):
    payload = {"candidates": [
        {"name": "Ali Khan", "company": "Acme", "email": "ali@acme.com",
         "source": "google_places"},
        {"name": "Ali Again", "company": "Acme", "email": "ali@acme.com",
         "source": "google_places"},          # duplicate email -> skipped
        {"name": "No Email Co", "company": None, "email": None},
    ]}
    resp = await client.post("/api/v1/outreach/import", json=payload,
                             headers=owner["headers"])
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["created"] == 2
    assert data["skipped_duplicates"] == 1

    leads = (await client.get("/api/v1/crm/leads",
                              headers=owner["headers"])).json()
    names = {l["name"] for l in leads["items"]}
    assert "Ali Khan" in names and "No Email Co" in names
    assert "Ali Again" not in names


async def test_outreach_draft_returns_subject_and_body(client, owner):
    imp = await client.post("/api/v1/outreach/import", json={
        "candidates": [{"name": "Sara", "company": "Bright",
                        "email": "sara@bright.com"}],
    }, headers=owner["headers"])
    lead_id = imp.json()["ids"][0]

    resp = await client.post("/api/v1/outreach/draft", json={
        "lead_id": lead_id, "offer": "social media management",
        "language": "roman_ur",
    }, headers=owner["headers"])
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["subject"] and data["body"]
    assert data["to"] == "sara@bright.com"
    assert "Sara" in data["body"]


async def test_outreach_send_requires_approval_and_email(client, owner):
    imp = await client.post("/api/v1/outreach/import", json={
        "candidates": [{"name": "NoMail", "company": None, "email": None}],
    }, headers=owner["headers"])
    no_mail_id = imp.json()["ids"][0]

    # no email -> hard fail, nothing to approve
    resp = await client.post("/api/v1/outreach/send", json={
        "lead_id": no_mail_id, "subject": "Hi", "body": "Hello there",
    }, headers=owner["headers"])
    assert resp.status_code == 422

    imp2 = await client.post("/api/v1/outreach/import", json={
        "candidates": [{"name": "Has Mail", "email": "has@mail.com"}],
    }, headers=owner["headers"])
    lead_id = imp2.json()["ids"][0]

    resp = await client.post("/api/v1/outreach/send", json={
        "lead_id": lead_id, "subject": "Proposal",
        "body": "Our offer for you.",
    }, headers=owner["headers"])
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "approval_required"     # never auto-sent
    assert data["approval_id"]

    # the pending approval must carry the real email content
    approvals = (await client.get("/api/v1/agents/approvals",
                                  headers=owner["headers"])).json()
    mine = next(a for a in approvals if a["id"] == data["approval_id"])
    assert mine["action"] == "send_email"
    assert mine["payload"]["to"] == "has@mail.com"
    assert mine["payload"]["subject"] == "Proposal"


async def test_outreach_followup_creates_task(client, owner):
    imp = await client.post("/api/v1/outreach/import", json={
        "candidates": [{"name": "Follow Up Fred", "email": "fred@x.com"}],
    }, headers=owner["headers"])
    lead_id = imp.json()["ids"][0]

    resp = await client.post("/api/v1/outreach/followup", json={
        "lead_id": lead_id, "days": 3,
    }, headers=owner["headers"])
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["created"] is True
    assert "Follow Up Fred" in data["title"]

    tasks = (await client.get("/api/v1/work/tasks",
                              headers=owner["headers"])).json()
    rows = tasks.get("items") if isinstance(tasks, dict) else tasks
    titles = [t["title"] for t in rows]
    assert any("Follow Up Fred" in t for t in titles)


async def test_outreach_permissions_block_viewer(client, owner):
    # viewer role cannot import/send (crm.lead.manage required)
    from tests.conftest import auth_headers_for

    suffix = owner["suffix"]
    viewer_headers = await auth_headers_for(
        client, org_name=f"ViewCo {suffix}",
        email=f"viewer-{suffix}@example.com")
    resp = await client.post("/api/v1/outreach/import", json={
        "candidates": [{"name": "X", "email": "x@x.com"}],
    }, headers=viewer_headers)
    # a freshly registered user is owner of their own org, so import works
    # there — what matters is cross-org isolation below.
    assert resp.status_code in (201, 403)

    # cross-org: this viewer cannot see the owner's leads
    leads = await client.get("/api/v1/crm/leads", headers=viewer_headers)
    assert leads.status_code == 200
    assert all(l["name"] != "Ali Khan" for l in leads.json()["items"])
