"""Memory recall — honest keyword fallback + semantic ranking.

No test here touches the real network: conftest clears GEMINI_API_KEY
so embed_texts() returns None, and the semantic path monkeypatches the
embedder with fixed vectors.
"""
from __future__ import annotations

import json

from app.api.v1 import ai as ai_api
from app.core.config import settings
from app.modules.ai.embeddings import cosine, load_embedding


async def _save(client, h, key: str, value: str):
    r = await client.post("/api/v1/ai/memory", json={
        "key": key, "value": value, "kind": "fact",
    }, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


# ------------------------------------------------------------- unit level
def test_cosine_similarity():
    assert cosine([1.0, 0.0], [1.0, 0.0]) == 1.0
    assert abs(cosine([1.0, 0.0], [0.0, 1.0])) < 1e-9
    assert cosine([1.0, 0.0], [-1.0, 0.0]) == -1.0
    # honest degenerate inputs -> 0.0, never a crash
    assert cosine([], [1.0]) == 0.0
    assert cosine([1.0, 2.0], [1.0]) == 0.0
    assert cosine([0.0, 0.0], [1.0, 0.0]) == 0.0


def test_load_embedding_rejects_garbage():
    assert load_embedding(None) is None
    assert load_embedding("") is None
    assert load_embedding("not json") is None
    assert load_embedding('{"a": 1}') is None
    assert load_embedding("[]") is None
    assert load_embedding("[0.1, 0.2]") == [0.1, 0.2]


def test_test_env_has_no_embedding_key():
    # conftest isolation guard — a real key would risk live API calls.
    assert settings.gemini_api_key == ""


# ------------------------------------------------------------ keyword mode
async def test_recall_without_key_is_keyword_and_honest(client, owner):
    h = owner["headers"]
    await _save(client, h, "report_day", "har somvar ko report bhejo")
    await _save(client, h, "printer_toner", "toner kabhi mat khareedna")

    r = await client.get("/api/v1/ai/memory/recall",
                         params={"q": "somvar report"}, headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mode"] == "keyword"
    assert "GEMINI_API_KEY" in body["note"]
    assert body["embedded"] == "0/2"
    assert body["results"][0]["key"] == "report_day"
    assert 0 < body["results"][0]["score"] <= 1


async def test_recall_requires_q(client, owner):
    r = await client.get("/api/v1/ai/memory/recall", headers=owner["headers"])
    assert r.status_code == 422


async def test_recall_no_match_returns_empty_not_all(client, owner):
    h = owner["headers"]
    await _save(client, h, "report_day", "har somvar ko report bhejo")
    r = await client.get("/api/v1/ai/memory/recall",
                         params={"q": "unrelated zebra"}, headers=h)
    body = r.json()
    assert body["mode"] == "keyword"
    assert body["results"] == []


async def test_recall_is_org_and_user_scoped(client, owner):
    h = owner["headers"]
    await _save(client, h, "secret_goal", "acme ka secret target hai X")
    # second user of the SAME org must not see the first user's memory
    r = await client.post("/api/v1/auth/register", json={
        "organization_name": "Acme",
        "email": "recall-other@example.com",
        "password": "Str0ng!Passw0rd",
        "full_name": "Other User",
    })
    if r.status_code == 201:  # fresh org (unique constraint on name)
        h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    else:
        r = await client.post("/api/v1/auth/login", json={
            "email": "recall-other@example.com",
            "password": "Str0ng!Passw0rd",
        })
        assert r.status_code == 200, r.text
        h2 = {"Authorization": f"Bearer {r.json()['access_token']}"}
    r = await client.get("/api/v1/ai/memory/recall",
                         params={"q": "secret target"}, headers=h2)
    assert r.json()["results"] == []


# ----------------------------------------------------------- semantic mode
async def test_upsert_without_key_reports_embedded_false(client, owner):
    out = await _save(client, owner["headers"], "style", "bullet points")
    assert out["embedded"] is False


async def test_semantic_recall_ranks_by_cosine(client, owner, monkeypatch):
    h = owner["headers"]
    # Two memories with fixed vectors: query points at the first.
    # printer's vector stays above the relevance floor (0.6) so both
    # results survive thresholding, ordered by cosine.
    vectors = {"budget": [1.0, 0.0], "printer": [0.8, 0.6]}

    async def fake_embed(texts):
        # upsert embeds "key: value"; recall embeds the query
        out = []
        for t in texts:
            if t.startswith("quarterly_budget"):
                out.append(vectors["budget"])
            elif t.startswith("printer_toner"):
                out.append(vectors["printer"])
            else:  # the recall query
                out.append([1.0, 0.0])
        return out

    monkeypatch.setattr(ai_api, "embed_texts", fake_embed)

    r1 = await client.post("/api/v1/ai/memory", json={
        "key": "quarterly_budget", "value": "budget numbers live in sheets",
        "kind": "fact",
    }, headers=h)
    assert r1.status_code == 201 and r1.json()["embedded"] is True
    r2 = await client.post("/api/v1/ai/memory", json={
        "key": "printer_toner", "value": "never buy toner again",
        "kind": "fact",
    }, headers=h)
    assert r2.status_code == 201 and r2.json()["embedded"] is True

    r = await client.get("/api/v1/ai/memory/recall",
                         params={"q": "where are the budget numbers"},
                         headers=h)
    body = r.json()
    assert body["mode"] == "semantic"
    assert body["note"] is None
    assert body["embedded"] == "2/2"
    assert body["results"][0]["key"] == "quarterly_budget"
    assert body["results"][0]["score"] > body["results"][1]["score"]
    assert body["results"][1]["key"] == "printer_toner"


async def test_semantic_falls_back_when_nothing_embedded(client, owner,
                                                         monkeypatch):
    h = owner["headers"]
    # save FIRST with the real (unconfigured) embedder -> no embedding
    await _save(client, h, "report_day", "har somvar ko report")
    # now the query CAN be embedded, but stored rows predate embeddings

    async def fake_embed(texts):
        return [[1.0, 0.0] for _ in texts]

    monkeypatch.setattr(ai_api, "embed_texts", fake_embed)

    r = await client.get("/api/v1/ai/memory/recall",
                         params={"q": "somvar report"}, headers=h)
    body = r.json()
    assert body["mode"] == "keyword"          # honest downgrade
    assert "embedded nahi" in body["note"]
    assert body["results"][0]["key"] == "report_day"


async def test_provider_failure_note_is_honest(client, owner, monkeypatch):
    # Key IS configured but the provider call fails -> the note must not
    # lie about "key empty"; it says unreachable/failed instead.
    monkeypatch.setattr(settings, "gemini_api_key", "configured-key")

    async def dead_embed(texts):
        return None  # simulate HTTP failure inside embed_texts

    monkeypatch.setattr(ai_api, "embed_texts", dead_embed)
    await _save(client, owner["headers"], "report_day", "har somvar report")

    r = await client.get("/api/v1/ai/memory/recall",
                         params={"q": "somvar report"},
                         headers=owner["headers"])
    body = r.json()
    assert body["mode"] == "keyword"
    assert "unreachable or failed" in body["note"]
    assert "GEMINI_API_KEY empty" not in body["note"]
    assert body["results"][0]["key"] == "report_day"


async def test_threshold_drops_unrelated_semantic_matches(client, owner,
                                                          monkeypatch):
    h = owner["headers"]
    # stored memory embeds to [0,1]; the query embeds to [1,0] — cosine 0.0
    # is below the relevance floor, so semantic ranking must NOT return a
    # confident-looking match for gibberish.
    async def fake_embed(texts):
        out = []
        for t in texts:
            out.append([0.0, 1.0] if t.startswith("stored_memory")
                       else [1.0, 0.0])
        return out

    monkeypatch.setattr(ai_api, "embed_texts", fake_embed)
    await _save(client, h, "stored_memory", "some unrelated value")

    r = await client.get("/api/v1/ai/memory/recall",
                         params={"q": "qq gibberish zebra"}, headers=h)
    body = r.json()
    assert body["mode"] == "keyword"              # honest downgrade
    assert "threshold" in body["note"]
    assert body["results"] == []                  # nothing close enough


async def test_upsert_after_value_change_refreshes_stored_vector(
        client, owner, monkeypatch):
    h = owner["headers"]
    calls: list[str] = []

    async def fake_embed(texts):
        calls.append(texts[0])
        return [[1.0, 0.0]]

    monkeypatch.setattr(ai_api, "embed_texts", fake_embed)
    await _save(client, h, "goal", "first value")
    r = await client.post("/api/v1/ai/memory", json={
        "key": "goal", "value": "second value", "kind": "fact",
    }, headers=h)
    assert r.status_code == 201 and r.json()["updated"] is True
    # both saves embedded, and the second used the NEW value
    assert calls == ["goal: first value", "goal: second value"]


async def test_stored_embedding_is_valid_json_vector(client, owner,
                                                     monkeypatch):
    h = owner["headers"]

    async def fake_embed(texts):
        return [[0.25, 0.75]]

    monkeypatch.setattr(ai_api, "embed_texts", fake_embed)
    out = await _save(client, h, "vec", "some value")
    assert out["embedded"] is True

    from sqlalchemy import select
    from app.core.database import SessionLocal
    from app.models.ai import MemoryEntry

    async with SessionLocal() as db:
        row = await db.scalar(select(MemoryEntry).where(
            MemoryEntry.key == "vec"))
        vec = load_embedding(row.embedding)
    assert vec == [0.25, 0.75]
    assert json.loads(row.embedding) == [0.25, 0.75]
