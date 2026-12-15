"""Desktop voice controls — mute / push-to-talk / history / e-stop hotkey.

Imports the real desktop/voice.py (stdlib-only at import time; audio libs
load lazily). Nothing here touches a microphone or the network except the
deliberate connection-refused honesty check on port 9.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT / "desktop") not in sys.path:
    sys.path.insert(0, str(_ROOT / "desktop"))

import voice  # noqa: E402  (path setup must precede import)


def test_mute_toggle_and_ptt_flags():
    voice._CTRL["muted"] = False
    voice._CTRL["ptt"] = False
    voice.toggle_mute()
    assert voice._CTRL["muted"] is True
    voice.toggle_mute()
    assert voice._CTRL["muted"] is False

    # push-to-talk is ignored while muted (honest, no ghost recording)
    voice._CTRL["muted"] = True
    voice.request_ptt()
    assert voice._CTRL["ptt"] is False

    voice._CTRL["muted"] = False
    voice.request_ptt()
    assert voice._CTRL["ptt"] is True
    voice._CTRL["ptt"] = False


def test_quit_listener_sets_flag():
    voice._CTRL["quit"] = False
    voice.quit_listener()
    assert voice._CTRL["quit"] is True
    voice._CTRL["quit"] = False


def test_history_roundtrip(tmp_path, capsys):
    voice.HISTORY_PATH = tmp_path / "voice_history.jsonl"
    voice.record_command_history("open chrome", "done")
    voice.record_command_history("aaj ke tasks batao", "3 pending")
    rows = [json.loads(line) for line in
            voice.HISTORY_PATH.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2
    assert rows[0]["command"] == "open chrome"
    assert rows[0]["reply"] == "done"
    assert rows[0]["ts"]
    assert voice.show_history() == 0
    out = capsys.readouterr().out
    assert "open chrome" in out
    assert "aaj ke tasks batao" in out


def test_show_history_empty(tmp_path, capsys):
    voice.HISTORY_PATH = tmp_path / "does_not_exist.jsonl"
    assert voice.show_history() == 0
    assert "No voice commands yet" in capsys.readouterr().out


def test_emergency_stop_failure_is_honest():
    # port 9 has nothing listening -> must NOT claim success
    out = voice.post_emergency_stop("http://127.0.0.1:9", "tok", "test")
    assert out.startswith("Emergency stop FAILED")


def test_emergency_stop_success_path(monkeypatch):
    class FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(
                {"active": True, "note": "locked"}).encode("utf-8")

    import urllib.request

    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda req, timeout=None: FakeResp())
    out = voice.post_emergency_stop("http://x", "tok", "test")
    assert out.startswith("EMERGENCY STOP ACTIVE")
    assert "locked" in out


def test_missing_libs_degrade_honestly(monkeypatch):
    # install_hotkeys/start_tray must return False (not raise) when the
    # optional libraries are unavailable — the listener keeps running.
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name in ("keyboard", "pystray", "PIL"):
            raise ImportError(f"{name} blocked for test")
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    assert voice.install_hotkeys("http://x", "tok") is False
    assert voice.start_tray("http://x", "tok") is False
