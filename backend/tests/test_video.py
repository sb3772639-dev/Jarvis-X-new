"""Video automation — script parsing, SRT building, job endpoints.

The heavy pipeline (LLM + TTS + ffmpeg) is NOT run here; create_job spawns it
as a background task, which tests neutralize with a stub.
"""
from __future__ import annotations

from app.modules.video.render import _chunks, _fmt_srt, build_srt
from app.modules.video.script import _extract_json, _validate


# ── script package parsing ──────────────────────────────────────────────

def test_extract_json_plain_object():
    pkg = _extract_json('{"title": "T", "scenes": []}')
    assert pkg["title"] == "T"


def test_extract_json_from_code_fence():
    raw = 'Here you go:\n```json\n{"title": "Fenced", "hashtags": ["a"]}\n```\ndone'
    pkg = _extract_json(raw)
    assert pkg["title"] == "Fenced"
    assert pkg["hashtags"] == ["a"]


def test_extract_json_rejects_non_json():
    try:
        _extract_json("sorry, I cannot help with that")
    except ValueError as exc:
        assert "no JSON object" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_validate_normalizes_package():
    pkg = _validate({
        "title": "  My Title  ",
        "description": "hello",
        "hashtags": ["#Money", " SAVE ", ""],
        "scenes": [
            {"heading": "A", "text": "t", "narration": "one"},
            {"heading": "B", "text": "t", "narration": ""},   # dropped
            {"heading": "C", "text": "t", "narration": "two"},
            {"heading": "D", "text": "t", "narration": "three"},
        ],
    })
    assert pkg["title"] == "My Title"
    assert pkg["hashtags"] == ["money", "save"]
    assert len(pkg["scenes"]) == 3  # empty narration dropped


def test_validate_rejects_too_few_scenes():
    try:
        _validate({"title": "T", "scenes": [{"heading": "a", "text": "b", "narration": "c"}]})
    except ValueError as exc:
        assert "scenes" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_validate_rejects_missing_title():
    try:
        _validate({"scenes": []})
    except ValueError as exc:
        assert "title" in str(exc)
    else:
        raise AssertionError("expected ValueError")


# ── caption chunks + SRT ────────────────────────────────────────────────

class _W:
    """Stand-in for edge-tts WordBoundary events."""
    def __init__(self, text: str, start: float, end: float):
        self.text, self.start, self.end = text, start, end


def test_chunks_group_words_without_duplicates():
    words = [
        _W("every", 0.0, 0.4), _W("income", 0.4, 0.9),
        _W("invest", 0.9, 1.4), _W("early", 1.4, 1.9),
    ]
    chunks = _chunks(words, duration=2.5, narration_text="")
    texts = [c[0] for c in chunks]
    joined = " ".join(texts)
    assert joined.split() == [w.text for w in words], "no duplicate or lost words"
    # timings never overlap and stay inside the scene
    for i, (_, s, e) in enumerate(chunks):
        assert 0.0 <= s <= e <= 2.5 + 1e-6
        if i:
            assert s >= chunks[i - 1][2] - 1e-6, "captions must not overlap"


def test_chunks_dedupe_consecutive_repeated_words():
    words = [_W("small", 0.0, 0.4), _W("small", 0.4, 0.8), _W("tip", 0.8, 1.2)]
    chunks = _chunks(words, duration=2.0, narration_text="")
    assert " ".join(c[0] for c in chunks).split() == ["small", "tip"]


def test_chunks_respect_word_limit():
    words = [_W(f"w{i}", i * 0.3, i * 0.3 + 0.3) for i in range(10)]
    chunks = _chunks(words, duration=4.0, narration_text="")
    assert all(len(c[0].split()) <= 7 for c in chunks)


def test_chunks_fallback_even_split_without_word_timings():
    text = "one two three four five six seven eight nine"
    chunks = _chunks([], duration=9.0, narration_text=text)
    assert chunks, "fallback must produce captions"
    assert chunks[0][1] == 0.0
    assert abs(chunks[-1][2] - 9.0) < 1e-6
    # every word appears exactly once, in order
    assert " ".join(c[0] for c in chunks).split() == text.split()


def test_build_srt_offsets_and_skips_blank_captions():
    scenes = [
        (0.0, [("hello world", 0.0, 2.0), ("", 2.0, 2.5), ("bye", 2.5, 3.0)]),
        (10.0, [("second scene", 0.5, 1.5)]),
    ]
    srt = build_srt(scenes)
    blocks = [b for b in srt.strip().split("\n\n") if b]
    assert len(blocks) == 3, "blank captions are skipped"
    first, second, third = blocks
    assert first.startswith("1\n00:00:00,000 --> 00:00:02,000\nhello world")
    assert second.startswith("2\n00:00:02,500")
    # second scene's offset (10s) is applied
    assert third.startswith("3\n00:00:10,500 --> 00:00:11,500\nsecond scene")


def test_fmt_srt_formats_hours_minutes_seconds_ms():
    assert _fmt_srt(0.0) == "00:00:00,000"
    assert _fmt_srt(3661.5) == "01:01:01,500"


# ── API endpoints ───────────────────────────────────────────────────────

async def _stub_pipeline(monkeypatch):
    """Replace the real pipeline with a no-op (no LLM/TTS/ffmpeg in tests)."""
    from app.modules.video import pipeline

    async def fake_run(job_id, org_id, user_id, topic, language):
        return None

    monkeypatch.setattr(pipeline, "run_job", fake_run)


async def test_create_and_list_video_jobs(client, owner, monkeypatch):
    await _stub_pipeline(monkeypatch)
    h = owner["headers"]

    r = await client.post("/api/v1/video/jobs", json={
        "topic": "5 tips to save money", "language": "en",
    }, headers=h)
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "queued"
    assert job["topic"] == "5 tips to save money"
    assert job["has_video"] is False

    r = await client.get("/api/v1/video/jobs", headers=h)
    assert r.status_code == 200
    assert any(j["id"] == job["id"] for j in r.json())


async def test_video_job_is_tenant_scoped(client, owner, monkeypatch):
    await _stub_pipeline(monkeypatch)
    r = await client.post("/api/v1/video/jobs", json={
        "topic": "private topic one", "language": "en",
    }, headers=owner["headers"])
    job_id = r.json()["id"]

    # another org must not see or fetch this job
    import uuid
    from tests.conftest import auth_headers_for
    suffix = uuid.uuid4().hex[:8]
    h_b = await auth_headers_for(
        client, org_name=f"VidOther {suffix}", email=f"vid-{suffix}@example.com")

    r = await client.get("/api/v1/video/jobs", headers=h_b)
    assert all(j["id"] != job_id for j in r.json())

    r = await client.get(f"/api/v1/video/jobs/{job_id}", headers=h_b)
    assert r.status_code == 404

    r = await client.get(f"/api/v1/video/jobs/{job_id}/file?kind=video", headers=h_b)
    assert r.status_code == 404


async def test_video_create_validates_topic(client, owner, monkeypatch):
    await _stub_pipeline(monkeypatch)
    r = await client.post("/api/v1/video/jobs", json={
        "topic": "ab", "language": "en",
    }, headers=owner["headers"])
    assert r.status_code == 422  # pydantic min_length=3


async def test_video_requires_permission(client, owner, monkeypatch):
    await _stub_pipeline(monkeypatch)
    # anonymous caller is rejected
    r = await client.get("/api/v1/video/jobs")
    assert r.status_code == 401


async def test_download_file_not_ready_yet(client, owner, monkeypatch):
    await _stub_pipeline(monkeypatch)
    r = await client.post("/api/v1/video/jobs", json={
        "topic": "file not ready topic", "language": "en",
    }, headers=owner["headers"])
    job_id = r.json()["id"]

    for kind in ("video", "srt", "meta"):
        r = await client.get(
            f"/api/v1/video/jobs/{job_id}/file?kind={kind}",
            headers=owner["headers"],
        )
        assert r.status_code == 404, f"{kind}: {r.text}"

    r = await client.get(
        f"/api/v1/video/jobs/{job_id}/file?kind=nope", headers=owner["headers"])
    assert r.status_code == 404


async def test_upload_before_ready_is_rejected(client, owner, monkeypatch):
    await _stub_pipeline(monkeypatch)
    r = await client.post("/api/v1/video/jobs", json={
        "topic": "upload too early topic", "language": "en",
    }, headers=owner["headers"])
    job_id = r.json()["id"]

    r = await client.post(f"/api/v1/video/jobs/{job_id}/youtube",
                          headers=owner["headers"])
    assert r.status_code == 400 or r.status_code == 422, r.text


async def test_youtube_status_reports_configuration(client, owner):
    from app.modules.video import youtube
    r = await client.get("/api/v1/video/youtube/status", headers=owner["headers"])
    assert r.status_code == 200
    data = r.json()
    assert data["configured"] is youtube.is_configured()
    assert data["connected"] in (True, False)
