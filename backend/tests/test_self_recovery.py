"""Self-recovery tests (spec §15) — Phase D.

Teen hisse:
1. resume watcher — wall-clock gap (sleep/freeze) par stale DB pool +
   Redis client reset. Bina asli system-sleep ke: injected clock.
2. voice listener retry — WinError 64 (transient network) par ek retry,
   timeout par bilkul nahi, honest message hamesha.
3. process watchdog — `decide()` pure logic + asli health probe.

Koi bhi test asli process kill nahi karta (restart handlers monkeypatched).
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import socket
import sys
import time
import urllib.error
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
for _sub in ("desktop", "infra"):
    if str(_ROOT / _sub) not in sys.path:
        sys.path.insert(0, str(_ROOT / _sub))

import jarvis_watchdog as jw  # noqa: E402
import voice  # noqa: E402
from app.core.resume import recover_after_resume, resume_watcher  # noqa: E402


# ====================================================== 1. resume watcher
def test_resume_watcher_fires_once_on_wall_clock_gap():
    """Cadence ke beech me 1s ki jagah 0.98s ka jump = sleep → ek fire."""
    async def scenario():
        stop = asyncio.Event()
        times = iter([0.0, 0.01, 0.02, 1.0, 1.01])  # init, t1, t2, JUMP
        fires: list[int] = []

        async def on_resume():
            fires.append(1)
            stop.set()

        await asyncio.wait_for(
            resume_watcher(stop, interval=0.01, gap=0.05,
                           on_resume=on_resume, clock=lambda: next(times)),
            timeout=2)
        return fires

    assert asyncio.run(scenario()) == [1]


def test_resume_watcher_silent_on_normal_cadence():
    """Har tick par normal gap = koi recovery nahi (false positive nahi)."""
    async def scenario():
        stop = asyncio.Event()
        calls = {"n": 0}

        def clock():
            calls["n"] += 1
            if calls["n"] >= 4:
                stop.set()  # 4th tick ke baad band
            return calls["n"] * 0.01  # hamesha 0.01s cadence

        fires: list[int] = []

        async def on_resume():
            fires.append(1)

        await asyncio.wait_for(
            resume_watcher(stop, interval=0.01, gap=0.05,
                           on_resume=on_resume, clock=clock),
            timeout=2)
        return fires

    assert asyncio.run(scenario()) == []


async def test_recover_after_resume_disposes_pool_and_redis(monkeypatch):
    from app.core import database, ratelimit

    called: dict[str, bool] = {}

    class FakeEngine:  # AsyncEngine.dispose instance-par patch ho nahi sakta
        async def dispose(self):
            called["db"] = True

    def fake_drop():
        called["redis"] = True

    monkeypatch.setattr(database, "engine", FakeEngine())
    monkeypatch.setattr(ratelimit, "drop_redis_client", fake_drop)
    await recover_after_resume()
    assert called == {"db": True, "redis": True}


def test_drop_redis_client_closes_stale_client(monkeypatch):
    from app.core import ratelimit

    class FakeRedis:
        def __init__(self):
            self.closed = False

        def close(self):
            self.closed = True

    fake = FakeRedis()
    monkeypatch.setattr(ratelimit, "_redis_client", fake)
    ratelimit.drop_redis_client()
    assert ratelimit._redis_client is None  # agle check par naya banega
    assert fake.closed                      # purana band
    # dobara drop = no-op (crash nahi)
    ratelimit.drop_redis_client()


# ==================================================== 2. listener retry
class _FakeResp:
    def __init__(self, payload: dict):
        self._payload = payload

    def read(self) -> bytes:
        return json.dumps(self._payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_voice_command_retries_winerror64_then_succeeds(monkeypatch):
    """Sleep-resume wala pehla connection WinError 64 deta hai → ek retry."""
    monkeypatch.setattr(voice, "_RETRY_DELAY_S", 0.0)
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError(64, "The specified network name is no longer "
                              "available.")
        return _FakeResp({"reply": "Hello"})

    monkeypatch.setattr(voice.urllib.request, "urlopen", fake_urlopen)
    out = voice.run_command_on_server("http://127.0.0.1:8000", "tok", "hi")
    assert out == "Hello"
    assert calls["n"] == 2  # exactly ek retry — infinite loop nahi


def test_voice_command_honest_message_after_final_failure(monkeypatch):
    monkeypatch.setattr(voice, "_RETRY_DELAY_S", 0.0)
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        raise OSError(64, "network name is no longer available")

    monkeypatch.setattr(voice.urllib.request, "urlopen", fake_urlopen)
    out = voice.run_command_on_server("http://127.0.0.1:8000", "tok", "hi")
    assert out == "I could not reach the JARVIS X server."
    assert calls["n"] == 2  # ek retry, phir imandar jawab


def test_voice_command_timeout_is_not_retried(monkeypatch):
    """Timeout = server slow (stale network nahi) — dobara wait bekaar."""
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        raise TimeoutError("timed out")

    monkeypatch.setattr(voice.urllib.request, "urlopen", fake_urlopen)
    out = voice.run_command_on_server("http://127.0.0.1:8000", "tok", "hi",
                                      timeout=5)
    assert "too long" in out
    assert calls["n"] == 1  # bilkul nahi retry


def test_voice_command_http_401_not_retried(monkeypatch):
    calls = {"n": 0}

    def fake_urlopen(req, timeout=None):
        calls["n"] += 1
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized",
                                     None, None)

    monkeypatch.setattr(voice.urllib.request, "urlopen", fake_urlopen)
    out = voice.run_command_on_server("http://127.0.0.1:8000", "tok", "hi")
    assert "pairing" in out.lower()
    assert calls["n"] == 1  # server ne jawab diya — retry ka matlab nahi


# ====================================================== 3. watchdog
def test_decide_backend_restart_after_three_fails():
    st = jw.WatchState()
    assert jw.decide(st, backend_ok=True, listener_age=5.0, now=100.0) == []
    assert jw.decide(st, backend_ok=False, listener_age=5.0, now=101.0) == []
    assert jw.decide(st, backend_ok=False, listener_age=5.0, now=102.0) == []
    assert jw.decide(st, backend_ok=False, listener_age=5.0,
                     now=103.0) == ["restart_backend"]
    assert st.backend_fails == 0  # restart ke baad counter fresh


def test_decide_cooldown_blocks_restart_storm():
    st = jw.WatchState(backend_fails=3, last_backend_restart=990.0)
    # 10s pehle restart hua — fail ho toh bhi abhi rukna hai
    assert jw.decide(st, backend_ok=False, listener_age=5.0,
                     now=1000.0) == []
    assert st.backend_fails >= 3  # counting zinda hai (har fail badhta hai)
    # cooldown khatam → restart
    assert jw.decide(st, backend_ok=False, listener_age=5.0,
                     now=1300.0) == ["restart_backend"]


def test_decide_listener_rules():
    st = jw.WatchState()
    assert jw.decide(st, backend_ok=True, listener_age=5.0, now=100.0) == []
    assert jw.decide(st, backend_ok=True, listener_age=None,
                     now=100.0) == []          # disabled (NoVoice)
    assert jw.decide(st, backend_ok=True, listener_age=math.inf,
                     now=100.0) == ["restart_listener"]  # log hi nahi
    assert jw.decide(st, backend_ok=True, listener_age=200.0,
                     now=101.0) == []          # cooldown active
    st2 = jw.WatchState()
    assert jw.decide(st2, backend_ok=True, listener_age=200.0,
                     now=100.0) == ["restart_listener"]
    assert st2.last_listener_restart == 100.0


def test_heartbeat_age_real_file(tmp_path):
    log = tmp_path / "voice.log"
    log.write_text("wake scan line\n", encoding="utf-8")
    now = time.time()
    # mtime aur time.time() thoda clock-skew dikha sakte hain (µs level)
    assert abs(jw.heartbeat_age(log, now=now)) < 5
    os.utime(log, (now - 3600, now - 3600))
    assert jw.heartbeat_age(log, now=now) == pytest.approx(3600, abs=5)
    # missing file = listener bilkul nahi chal raha
    assert jw.heartbeat_age(tmp_path / "missing.log") == math.inf


def test_health_check_true_against_live_server():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert jw.health_check(
            f"http://127.0.0.1:{srv.server_port}/health", timeout=2) is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_health_check_false_when_backend_down():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # band port = connection refused
    assert jw.health_check(f"http://127.0.0.1:{port}/", timeout=1) is False


def test_run_once_dispatches_restart_handler(monkeypatch):
    """run_once:3 fails → handler ek baar call (asli kill kabhi nahi)."""
    st = jw.WatchState()
    monkeypatch.setattr(jw, "health_check", lambda *a, **k: False)
    monkeypatch.setattr(jw, "heartbeat_age", lambda *a, **k: 1.0)
    fired: list[str] = []
    monkeypatch.setitem(jw._HANDLERS, "restart_backend",
                        lambda: fired.append("backend"))
    for i in range(3):
        jw.run_once(st, now=10_000.0 + i)
    assert fired == ["backend"]
    assert st.actions_done == ["restart_backend"]
