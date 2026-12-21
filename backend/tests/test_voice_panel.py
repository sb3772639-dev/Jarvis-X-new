"""Voice control panel tests (spec §6) — app/api/v1/voice.py.

Honesty locks:
- status sirf asli file/log data dikhata hai (fake meter nahi),
- config write whitelist + clamp karta hai (desktop ke rules se same),
- mutations org.edit maangte hain (viewer 403), audit record hota hai.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT / "desktop") not in sys.path:
    sys.path.insert(0, str(_ROOT / "desktop"))

from app.api.v1 import voice as vp  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    """Saare voice files tmp me (user ke asli %LOCALAPPDATA% ko chhuna nahi)."""
    monkeypatch.setattr(vp, "_jarvis_dir", lambda: tmp_path)
    yield


# ------------------------------------------------------------- status
async def test_status_defaults_when_files_missing(client, owner):
    r = await client.get("/api/v1/voice/status", headers=owner["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    # config = desktop VOICE_CONFIG_DEFAULTS ka mirror
    assert set(body["config"]) == set(vp.CONFIG_DEFAULTS)
    assert body["config"]["wake_threshold"] == 0.15
    assert body["tts"] == {"rate": 0, "volume": 100, "voice": ""}
    # koi log nahi = koi fake level nahi
    assert body["mic_level"] is None
    assert body["latency"] is None
    assert body["listener"]["alive"] is False
    assert body["stt"]["offline_model"] in (True, False)
    assert body["apply_note"]


async def test_status_parses_real_log_lines(client, owner, tmp_path):
    """voice.log ke asli wake-scan + latency lines parse hoti hain."""
    log = tmp_path / "voice.log"
    log.write_text(
        "2026-12-21 14:00:00,000 INFO [voice] wake scan: best score 0.00, "
        "loudest 56 (threshold 0.15, need 1 in 2.5s)\n"
        "2026-12-21 14:00:05,000 INFO [voice] latency: wake=180ms stt=720ms "
        "dispatch=12ms ack=240ms e2e=1150ms [local]\n",
        encoding="utf-8")
    r = await client.get("/api/v1/voice/status", headers=owner["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["mic_level"]["loudest"] == 56.0
    assert body["mic_level"]["score"] == 0.0
    assert body["latency"]["wake"] == 180
    assert body["latency"]["stt"] == 720
    assert body["latency"]["e2e"] == 1150
    # fresh mtime = listener alive (asli freshness, koi guess nahi)
    assert body["listener"]["alive"] is True
    assert body["listener"]["age_seconds"] < 60


async def test_status_listener_dead_when_log_stale(client, owner, tmp_path):
    log = tmp_path / "voice.log"
    log.write_text("old line\n", encoding="utf-8")
    old = time.time() - 3600
    os.utime(log, (old, old))
    r = await client.get("/api/v1/voice/status", headers=owner["headers"])
    assert r.status_code == 200
    assert r.json()["listener"]["alive"] is False
    assert r.json()["listener"]["age_seconds"] > 60


# ------------------------------------------------------------ config
async def test_update_config_clamps_and_audits(client, owner, tmp_path):
    r = await client.put(
        "/api/v1/voice/config",
        json={"wake_threshold": 5.0, "mic_gain_db": -5,
              "stt_language": "ur-PK"},
        headers=owner["headers"])
    assert r.status_code == 200, r.text
    body = r.json()
    # desktop ke hi clamps: threshold ≤0.95, gain ≥0
    assert body["config"]["wake_threshold"] == 0.95
    assert body["config"]["mic_gain_db"] == 0.0
    assert body["config"]["stt_language"] == "ur-PK"
    assert sorted(body["updated"]) == ["mic_gain_db", "stt_language",
                                       "wake_threshold"]
    # file par persist
    saved = json.loads((tmp_path / "voice_config.json").read_text(
        encoding="utf-8"))
    assert saved["stt_language"] == "ur-PK"
    # audit trail
    logs = await client.get(
        "/api/v1/security/audit-logs?action=voice.config_updated",
        headers=owner["headers"])
    assert logs.status_code == 200
    assert logs.json()["items"], "audit record missing"


async def test_update_config_unknown_key_rejected(client, owner):
    r = await client.put("/api/v1/voice/config",
                         json={"evil_key": 1}, headers=owner["headers"])
    assert r.status_code == 422


async def test_update_config_empty_rejected(client, owner):
    r = await client.put("/api/v1/voice/config", json={},
                         headers=owner["headers"])
    assert r.status_code == 422


async def test_update_config_merges_previous_values(client, owner, tmp_path):
    await client.put("/api/v1/voice/config",
                     json={"wake_need": 3}, headers=owner["headers"])
    r = await client.put("/api/v1/voice/config",
                         json={"ptt_hotkey": "ctrl+alt+y"},
                         headers=owner["headers"])
    cfg = r.json()["config"]
    assert cfg["wake_need"] == 3          # purani value zinda
    assert cfg["ptt_hotkey"] == "ctrl+alt+y"
    assert cfg["wake_threshold"] == 0.15  # defaults bhi zinda


# --------------------------------------------------------------- tts
async def test_update_tts_clamps(client, owner, tmp_path):
    r = await client.put("/api/v1/voice/tts",
                         json={"rate": 999, "volume": -3},
                         headers=owner["headers"])
    assert r.status_code == 200, r.text
    tts = r.json()["tts"]
    assert tts["rate"] == 10
    assert tts["volume"] == 0
    saved = json.loads((tmp_path / "voice_settings.json").read_text(
        encoding="utf-8"))
    assert saved["rate"] == 10


# -------------------------------------------------------------- rbac
async def test_viewer_can_read_but_not_write(client, owner):
    # viewer invite + accept (monitors test wala hi pattern)
    suffix = owner["suffix"]
    inv = await client.post("/api/v1/orgs/members/invite", json={
        "email": f"viewer-{suffix}@example.com", "role": "viewer",
    }, headers=owner["headers"])
    assert inv.status_code in (200, 201), inv.text
    acc = await client.post("/api/v1/auth/accept-invite", json={
        "invite_token": inv.json()["invite_token"],
        "password": "Str0ng!Passw0rd", "full_name": "Viewer",
    })
    assert acc.status_code in (200, 201), acc.text
    vh = {"Authorization": f"Bearer {acc.json()['access_token']}"}

    r = await client.get("/api/v1/voice/status", headers=vh)
    assert r.status_code == 200, "viewer ko status padhna chahiye"
    r = await client.put("/api/v1/voice/config",
                         json={"wake_need": 2}, headers=vh)
    assert r.status_code == 403, "viewer config change nahi kar sakta"
    r = await client.put("/api/v1/voice/tts", json={"rate": 1}, headers=vh)
    assert r.status_code == 403


# ------------------------------------------- desktop drift guard
def test_config_defaults_match_desktop_voice():
    """Backend mirror desktop/voice.py ke defaults se drift nahi kar sakta."""
    import voice as desktop_voice
    assert set(vp.CONFIG_DEFAULTS) == set(desktop_voice.VOICE_CONFIG_DEFAULTS)
    for key, val in vp.CONFIG_DEFAULTS.items():
        assert desktop_voice.VOICE_CONFIG_DEFAULTS[key] == val, key
