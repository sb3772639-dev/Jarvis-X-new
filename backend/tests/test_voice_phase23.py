"""Phase 2 + Phase 3 voice tests (Part 1 prompt).

Phase 2: adaptive endpointing, latency instrumentation, offline STT
fallback, background dispatch + reply flush.
Phase 3: YouTube media playback control (honest verification claims).

Yeh file desktop/voice.py ke pure-logic hisson par hai — mic/speaker
zaroori nahi (fake streams), isliye CI-safe.
"""
import json
import logging
import sys
import time
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT / "desktop") not in sys.path:
    sys.path.insert(0, str(_ROOT / "desktop"))

import voice  # noqa: E402  (path setup must precede import)


@pytest.fixture(autouse=True)
def _clean_state():
    """Queue/latency flags leak na karein — har test ke baad fresh."""
    voice._REPLY_Q.clear()
    voice._LAT.clear()
    yield
    voice._REPLY_Q.clear()
    voice._LAT.clear()


# ------------------------------------------------------------- helpers
class _FakeStream:
    """Feeds `n_speech` loud chunks, then silence forever."""

    def __init__(self, speech: bytes, silence: bytes, n_speech: int):
        self._speech, self._silence, self._n = speech, silence, n_speech
        self._i = 0

    def read(self, n, exception_on_overflow=False):
        self._i += 1
        return self._speech if self._i <= self._n else self._silence


def _chunk(value: int) -> bytes:
    import numpy as np
    return np.full(voice.CHUNK, value, dtype=np.int16).tobytes()


# ------------------------------------------- Phase 2: adaptive endpointing
# NOTE: _FakeStream chunks instantly deta hai — isliye endpointing ki
# duration CHUNK-COUNT se naapi jati hai (dt = CHUNK/rate = 80ms).
def test_adaptive_endpoint_fluent_ends_in_1s():
    """Fluent command (>=0.5s run, >=0.6s total) ke baad 1s rukawat =
    complete (spec). 20 speech chunks (1.6s) then silence."""
    stream = _FakeStream(speech=_chunk(100), silence=_chunk(0),
                         n_speech=20)
    pcm, speech_s = voice.record_command(
        stream, 16000, noise=5.0, max_seconds=8.0,
        pause_fluent=1.0, pause_max=4.5, pre_wait=3.0)
    assert speech_s >= 0.6, speech_s
    # 20 speech + ~13 silence (1.0s) = ~33 reads; pause_max (4.5s = 56
    # silence reads) tak NAHI ruka
    assert stream._i < 20 + 56, f"fluent endpoint too slow: {stream._i} reads"
    assert len(pcm) > 0


def test_adaptive_endpoint_fragmented_waits_pause_max():
    """Short/fragmented speech (<0.5s run) = user ruk gaya — pause_max
    tak wait (spec: 3-5s), 1s (fluent) me katna nahi."""
    stream = _FakeStream(speech=_chunk(100), silence=_chunk(0),
                         n_speech=3)             # 0.24s only
    _, speech_s = voice.record_command(
        stream, 16000, noise=5.0, max_seconds=8.0,
        pause_fluent=1.0, pause_max=3.0, pre_wait=3.0)
    assert speech_s < 0.6, speech_s
    # 3 speech + ~38 silence (3.0s pause_max) — fluent (1.0s = 12 reads)
    # par katna chahiye tha agar fluent hota
    assert stream._i >= 3 + 30, (
        f"fragmented cut too early: {stream._i} reads (fluent=12 silence)")


def test_adaptive_endpoint_no_speech_gives_up_after_pre_wait():
    stream = _FakeStream(speech=_chunk(100), silence=_chunk(0),
                         n_speech=0)
    _, speech_s = voice.record_command(
        stream, 16000, noise=5.0, max_seconds=8.0,
        pause_fluent=1.0, pause_max=3.0, pre_wait=1.0)
    assert speech_s == 0.0
    # ~13 reads (1.0s pre_wait) par hi give-up — max_seconds (100 reads)
    # tak wait nahi
    assert stream._i < 30, f"no-speech wait too long: {stream._i} reads"


def test_voice_config_endpoint_and_mic_device_clamps(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "VOICE_CONFIG_PATH",
                        tmp_path / "voice_config.json")
    voice.VOICE_CONFIG_PATH.write_text(
        json.dumps({"endpoint_fluent_s": 99, "endpoint_pause_s": 0.1,
                    "endpoint_pre_s": 0.01, "mic_device": "x" * 200}),
        encoding="utf-8")
    cfg = voice.load_voice_config()
    assert cfg["endpoint_fluent_s"] == 3.0        # hi clamp
    assert cfg["endpoint_pre_s"] == 2.0           # lo clamp
    # pause hamesha fluent + 0.5 (warna fragmented speech 1s me kat jaye)
    assert cfg["endpoint_pause_s"] == cfg["endpoint_fluent_s"] + 0.5
    assert len(cfg["mic_device"]) <= 80


# ------------------------------------------- Phase 2: latency instrumentation
def test_latency_log_reports_targets_and_clears(caplog):
    voice._LAT.clear()
    voice._latency_set("wake", 600.0)     # target 500 -> FAIL
    voice._latency_set("stt", 900.0)      # target 1500 -> OK
    voice._latency_set("e2e", 4200.0)     # koi target nahi -> sirf ms
    with caplog.at_level(logging.INFO):
        voice._log_latency()
    text = " ".join(r.message for r in caplog.records)
    assert "latency:" in text
    assert "wake=600ms" in text and "stt=900ms" in text
    assert "wake FAIL" in text and "stt OK" in text
    assert voice._LAT == {}               # next command fresh


def test_offline_stt_fallback_missing_model_is_empty(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "CONFIG_DIR", tmp_path)   # no models dir
    monkeypatch.setattr(voice, "_VOSK_MODEL", None)
    # en-* language -> model missing -> honest ""
    assert voice._transcribe_offline(b"\x00" * 32000, 16000, "en-US") == ""
    # non-en language -> model sirf en-IN hai -> "" (no false claims)
    assert voice._transcribe_offline(b"\x00" * 32000, 16000, "ur-PK") == ""


def test_transcribe_sets_stt_latency(monkeypatch):
    voice._LAT.clear()

    class _FakeRec:
        operation_timeout = None

        def recognize_google(self, audio, language=""):
            return "hello there"

    import speech_recognition as sr
    monkeypatch.setattr(sr, "Recognizer", _FakeRec)
    text, lang = voice.transcribe(b"\x01" * 32000, 16000, "en-US")
    assert text == "hello there"
    assert "stt" in voice._LAT and voice._LAT["stt"] >= 0.0


# ------------------------------------------- Phase 2: background dispatch
def test_dispatch_bg_queues_reply(monkeypatch):
    voice._REPLY_Q.clear()
    monkeypatch.setattr(voice, "run_command_on_server",
                        lambda *a, **k: "the reply text")
    voice._dispatch_bg("http://x", "tok", "open chrome", "en-US")
    assert len(voice._REPLY_Q) == 1
    orig, reply, anchor, srv_ms = voice._REPLY_Q[0]
    assert orig == "open chrome" and reply == "the reply text"
    assert srv_ms >= 0.0


def test_flush_replies_speaks_and_clears_queue(monkeypatch, caplog):
    voice._REPLY_Q.clear()
    voice._LAT.clear()
    spoken = []
    hist = []
    monkeypatch.setattr(voice, "speak", lambda t, v=None: spoken.append(t))
    monkeypatch.setattr(voice, "record_command_history",
                        lambda o, r: hist.append((o, r)))
    voice._REPLY_Q.append(("cmd a", "reply one", None, 123.0))
    voice._REPLY_Q.append(("cmd b", "reply two", None, 456.0))
    stream = _FakeStream(speech=_chunk(0), silence=_chunk(0), n_speech=0)
    with caplog.at_level(logging.INFO):
        voice._flush_replies(stream)
    assert spoken == ["reply one", "reply two"]   # order preserved
    assert hist == [("cmd a", "reply one"), ("cmd b", "reply two")]
    assert len(voice._REPLY_Q) == 0
    # har reply par apni latency line (server ms) gayi — aur _LAT fresh
    text = " ".join(r.message for r in caplog.records)
    assert "server=123ms" in text and "server=456ms" in text
    assert voice._LAT == {}


# ------------------------------------------- Phase 3: YouTube media control
def test_media_control_requires_video_context():
    # context ke bagair TTS wale hi rehte (volume up = TTS, YouTube nahi)
    assert voice._yt_control("volume up") is None
    assert voice._yt_control("stop speaking") is None
    # context ke saath = media control
    assert voice._yt_control("youtube pause karo") == "play_pause"
    assert voice._yt_control("video next") == "next"
    assert voice._yt_control("song mute karo") == "mute"
    assert voice._yt_control("youtube volume down") == "vol_down"
    assert voice._yt_control("video stop") == "stop"


def test_media_reply_is_honest_about_verification(monkeypatch):
    monkeypatch.setattr(voice, "_media_key", lambda a: True)
    monkeypatch.setattr(voice, "_playback_state",
                        lambda: "media-session Song [Playing]")
    r = voice._media_reply("play_pause", "en-US")
    assert "Play/pause" in r
    assert "[Playing]" in r                     # verified state boli

    # key hi nahi gaya -> KABHI mat claim karo ke chal gaya
    monkeypatch.setattr(voice, "_media_key", lambda a: False)
    r2 = voice._media_reply("next", "en-US")
    assert "nahi bhej saka" in r2 or "Could not send" in r2


def test_media_reply_without_verification_stays_honest(monkeypatch):
    monkeypatch.setattr(voice, "_media_key", lambda a: True)
    monkeypatch.setattr(voice, "_playback_state",
                        lambda: "koi YouTube window nahi mili")
    r = voice._media_reply("stop", "en-US")
    assert "koi YouTube window nahi mili" in r   # jhoot nahi
