"""Desktop voice controls — mute / push-to-talk / history / e-stop hotkey.

Imports the real desktop/voice.py (stdlib-only at import time; audio libs
load lazily). Nothing here touches a microphone or the network except the
deliberate connection-refused honesty check on port 9.
"""
from __future__ import annotations

import base64
import json
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT / "desktop") not in sys.path:
    sys.path.insert(0, str(_ROOT / "desktop"))

import voice  # noqa: E402  (path setup must precede import)


@pytest.fixture(autouse=True)
def _clean_engine_state():
    """Har test ke baad engine/process/flags taaki koi state na leak ho."""
    yield
    voice.close_engine()
    voice._SPEECH_PROCESS = None
    voice._CTRL.update({"muted": False, "ptt": False, "quit": False})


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


def test_stop_speaking_terminates_only_active_process():
    class FakeProcess:
        def __init__(self, returncode=None):
            self.returncode = returncode
            self.terminated = False

        def poll(self):
            return self.returncode

        def terminate(self):
            self.terminated = True
            self.returncode = -15

    active = FakeProcess()
    voice._SPEECH_PROCESS = active
    assert voice.stop_speaking() is True
    assert active.terminated is True

    finished = FakeProcess(returncode=0)
    voice._SPEECH_PROCESS = finished
    assert voice.stop_speaking() is False
    assert finished.terminated is False
    voice._SPEECH_PROCESS = None


def test_speak_tracks_and_clears_process(monkeypatch, tmp_path):
    class FakeProcess:
        returncode = None

        def wait(self, timeout=None):
            self.returncode = 0
            return 0

        def poll(self):
            return self.returncode

    fake = FakeProcess()
    monkeypatch.setattr(voice, "IS_WINDOWS", True)
    monkeypatch.setattr(voice, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(voice.subprocess, "Popen", lambda *a, **k: fake)
    voice._SPEECH_PROCESS = None

    voice.speak("Jarvis is ready")

    assert voice._SPEECH_PROCESS is None
    assert (tmp_path / "_say.txt").read_text(encoding="utf-8") == "Jarvis is ready"


def test_stop_speech_hotkey_is_registered(monkeypatch):
    import sys
    from types import SimpleNamespace

    registered = {}
    fake_keyboard = SimpleNamespace(
        add_hotkey=lambda key, callback: registered.__setitem__(key, callback)
    )
    monkeypatch.setitem(sys.modules, "keyboard", fake_keyboard)

    assert voice.install_hotkeys("http://127.0.0.1:9", "unused-test-token") is True
    assert registered["ctrl+alt+s"] is voice.stop_speaking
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


# --------------------------------------------------- capture / mic level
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


def test_record_command_hears_quiet_voice():
    """Regression: this mic's speaking voice measures RMS ~100.

    With the old floor of 150 a real command counted only 0.3s of
    speech, fell under the skip gate, and STT never ran (the user's
    words were silently lost). The new floor of 60 must count it.
    """
    stream = _FakeStream(speech=_chunk(100), silence=_chunk(0),
                         n_speech=10)          # 10 x 80ms = 0.8s of speech
    pcm, speech_s = voice.record_command(stream, 16000, noise=5.0,
                                         max_seconds=5.0)
    assert speech_s >= 0.4, f"quiet voice must count, got {speech_s}s"
    assert len(pcm) > 0


def test_record_command_ignores_room_noise():
    """RMS 30 ambient must NOT count as speech (floor 60 still clears
    the room — measured ambient on this mic: RMS 4-30)."""
    stream = _FakeStream(speech=_chunk(30), silence=_chunk(0), n_speech=0)
    _, speech_s = voice.record_command(stream, 16000, noise=5.0,
                                       max_seconds=0.15)
    assert speech_s == 0.0


def test_autogain_boosts_quiet_and_keeps_loud():
    import numpy as np

    quiet = np.full(1600, 1500, dtype=np.int16).tobytes()   # peak 1500
    boosted = np.frombuffer(voice._autogain(quiet), dtype=np.int16)
    assert int(np.max(np.abs(boosted))) >= 6000             # -> ~8000

    loud = np.full(1600, 9000, dtype=np.int16).tobytes()
    assert voice._autogain(loud) == loud                    # untouched

    silent = np.zeros(1600, dtype=np.int16).tobytes()
    assert voice._autogain(silent) == silent                # no boost of 0


# ------------------------------------------------- local instant replies
def test_local_chitchat_is_instant():
    r = voice.local_command("hello", "en-US")
    assert r and "listening" in r.lower()

    r = voice.local_command("who are you", "en-US")
    assert r and "jarvis" in r.lower()

    r = voice.local_command("what can you do", "en-US")
    assert r and ("apps" in r.lower() or "tasks" in r.lower())

    r = voice.local_command("khuda hafiz", "en-US")
    assert r


def test_local_never_steals_business_questions():
    # Real questions must still reach the AI server (honest scope):
    r = voice.local_command("how many leads do i have right now", "en-US")
    assert r is None
    r = voice.local_command("create a task for the weekly report", "en-US")
    assert r is None


# ------------------------------------------------------- persistent TTS engine
class _FakeBridge:
    """Scripted _EngineBridge stand-in — unit tests me koi PowerShell nahi.

    script: request() ko di gayi raw responses ki queue (None = death).
    Bina script ke standard responses milte hain.
    """

    def __init__(self, script=None, spawn_fail=False):
        self.script = list(script or [])
        self.spawn_fail = spawn_fail
        self.sent: list[str] = []
        self.alive = False                   # start tak dead (real jaisa)
        self.started = False
        self.closed = False

    def start(self, timeout=6.0):
        if self.spawn_fail:
            raise RuntimeError("spawn failed")
        self.started = True
        self.alive = True

    def request(self, command, expect, timeout=3.0):
        self.sent.append(command)
        if not self.alive:
            return None
        if self.script:
            item = self.script.pop(0)
            if item is None:
                self.alive = False
                return None
            return item
        if command == "STATE":
            return "STATE Ready"
        if command.startswith("SAY"):
            return "SAYING Speaking"
        return f"{command.split(' ', 1)[0]} OK"

    def close(self):
        self.closed = True
        self.alive = False


def _engine_with(monkeypatch, bridge):
    monkeypatch.setattr(voice, "_EngineBridge", lambda: bridge)
    return voice.TTSEngine()


def test_tts_engine_start_applies_settings_and_speaks_base64(monkeypatch):
    bridge = _FakeBridge()
    engine = _engine_with(monkeypatch, bridge)

    assert engine.start() is True
    assert bridge.started is True
    # saved settings live apply hoti hain (defaults: rate 0, volume 100,
    # voice "" = installed default — Phase 2: voice selection bhi)
    assert bridge.sent[:3] == ["RATE 0", "VOLUME 100", "VOICE "]

    assert engine.speak("Hello World") is True
    say = bridge.sent[3]
    assert say.startswith("SAY ")
    payload = say.split(" ", 1)[1]
    assert base64.b64decode(payload).decode("utf-8") == "Hello World"
    # playback completion tak STATE polls hue
    assert bridge.sent.count("STATE") >= 1


def test_tts_engine_grace_waits_out_ready_race(monkeypatch):
    # SAPI SAY ke turant baad Ready dikha sakta hai — engine ko jaldi
    # "done" nahi maanna chahiye jab tak busy state na dikhe.
    bridge = _FakeBridge()
    engine = _engine_with(monkeypatch, bridge)
    engine.start()
    # script SIRF speak phase ke liye (start ke RATE/VOLUME nahi chupata)
    bridge.script = [
        "SAYING Speaking",  # SAY ka response
        "STATE Ready",      # race: abhi shuru nahi hua
        "STATE Ready",      # grace ke andar
        "STATE Speaking",   # asli playback
        "STATE Ready",      # khatam
    ]
    assert engine.speak("short line") is True
    # 2 Ready ke baad wapas busy state tak pohnchna pada (jaldi return nahi)
    assert bridge.sent.count("STATE") >= 4
    assert not bridge.script, "scripted states should be consumed in order"


def test_tts_engine_spawn_fail_backs_off(monkeypatch):
    bridge = _FakeBridge(spawn_fail=True)
    engine = _engine_with(monkeypatch, bridge)

    assert engine.start() is False
    assert engine.last_error
    assert engine.speak("hello") is False   # fallback signal, no crash
    # 60s cooldown: foran retry bhi spawn nahi karega
    assert engine.ensure() is False
    assert bridge.started is False


def test_tts_engine_dead_midplayback_marks_dead(monkeypatch):
    bridge = _FakeBridge()
    engine = _engine_with(monkeypatch, bridge)
    engine.start()
    bridge.script = ["SAYING Speaking", None]   # STATE = engine death

    assert engine.speak("some text that was going to play") is False
    assert bridge.closed is True             # honest cleanup on death
    # 5s respawn back-off: turant dobara spawn nahi
    assert engine.ensure() is False


def test_voice_settings_clamp_persist_and_bump(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "VOICE_SETTINGS_PATH",
                        tmp_path / "voice_settings.json")

    # corrupt file -> honest defaults
    voice.VOICE_SETTINGS_PATH.write_text("{not json", encoding="utf-8")
    assert voice.load_voice_settings() == {"rate": 0, "volume": 100,
                                           "voice": ""}

    # clamp on save
    saved = voice.save_voice_settings({"rate": 99, "volume": -5})
    assert saved == {"rate": 10, "volume": 0, "voice": ""}
    assert voice.load_voice_settings() == saved

    # persist + bump + clamp at the edge
    assert voice.bump_voice_setting("rate", 1) == 10   # 10 + 1 -> clamped 10
    assert voice.load_voice_settings()["rate"] == 10
    assert voice.bump_voice_setting("volume", -10) == 0
    assert voice.bump_voice_setting("nope", 1) is None


def test_speak_falls_back_to_legacy(monkeypatch):
    # speak() Windows par hi engine/legacy path chalta hai — non-Windows par
    # wo print karta hai. Logic (engine fail -> legacy) platform-independent
    # hai, isliye flag stub karte hain (subprocess bhi monkeypatched hain).
    monkeypatch.setattr(voice, "IS_WINDOWS", True)
    calls = []
    monkeypatch.setattr(voice, "init_engine", lambda: None)
    monkeypatch.setattr(voice, "_legacy_speak",
                        lambda text, v=None: calls.append(text))
    voice.speak("Jarvis is ready")
    assert calls == ["Jarvis is ready"]

    # engine maujood ho lekin bolna fail kare -> phir bhi legacy
    class BrokenEngine:
        def speak(self, text):
            return False
    monkeypatch.setattr(voice, "init_engine", lambda: BrokenEngine())
    voice.speak("second reply")
    assert calls == ["Jarvis is ready", "second reply"]


def test_stop_pause_resume_gates(monkeypatch):
    bridge = _FakeBridge()                    # default state: Ready
    engine = _engine_with(monkeypatch, bridge)
    engine.start()
    bridge.sent.clear()

    # Ready par kuch nahi rukta (honest gate)
    assert engine.stop() is False
    assert engine.pause() is False
    assert "STOP" not in bridge.sent and "PAUSE" not in bridge.sent

    # Speaking par stop/pause kaam karte hain
    bridge.script = ["STATE Speaking", "STOPPED",
                     "STATE Speaking", "PAUSED"]
    assert engine.stop() is True
    assert "STOP" in bridge.sent
    assert engine.pause() is True
    assert "PAUSE" in bridge.sent

    # Paused par resume; Speaking par resume nahi
    bridge.script = ["STATE Speaking"]
    assert engine.resume() is False
    bridge.script = ["STATE Paused"]
    assert engine.resume() is True
    assert "RESUME" in bridge.sent


def test_local_voice_control_phrases(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "VOICE_SETTINGS_PATH",
                        tmp_path / "voice_settings.json")
    stopped = []
    monkeypatch.setattr(voice, "stop_speaking",
                        lambda: stopped.append(1) or True)

    # stop phrases hamesha local (business ho ya na ho)
    r = voice.local_command("stop speaking please", "en-US")
    assert r and "stop" in r.lower()
    r = voice.local_command("ruk jao", "en-US")
    assert r
    assert stopped == [1, 1]

    # speed/volume local sirf tab jab business word NA ho
    r = voice.local_command("tez bolo", "en-US")
    assert r and "speed" in r.lower()
    r = voice.local_command("volume up", "en-US")
    assert r and "volume" in r.lower()
    assert voice.load_voice_settings() == {"rate": 1, "volume": 100,
                                           "voice": ""}

    # business question kabhi chori nahi — server ko jati hai
    r = voice.local_command("volume up for the invoice summary", "en-US")
    assert r is None


def test_engine_singleton_lifecycle(monkeypatch):
    bridge = _FakeBridge()
    monkeypatch.setattr(voice, "_EngineBridge", lambda: bridge)

    e1 = voice.init_engine()
    assert e1 is not None
    e2 = voice.init_engine()
    assert e2 is e1                        # reuse, no second process

    voice.close_engine()
    assert voice._ENGINE is None

    e3 = voice.init_engine()
    assert e3 is not None and e3 is not e1  # fresh after close
    voice.close_engine()
    assert bridge.closed is True


# ------------------------------------------------- wake config + debug clips
def test_voice_config_defaults_persist_and_clamp(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "VOICE_CONFIG_PATH",
                        tmp_path / "voice_config.json")
    monkeypatch.setattr(voice, "CONFIG_DIR", tmp_path)

    # defaults first load par hi file me likh jati hain (editable, no hardcode)
    cfg = voice.load_voice_config()
    assert cfg == {"wake_threshold": 0.15, "wake_need": 1,
                   "stt_language": "en-IN", "ptt_hotkey": "f8",
                   "mic_gain_db": 20, "mic_device": "",
                   "endpoint_pre_s": 5.0, "endpoint_fluent_s": 1.0,
                   "endpoint_pause_s": 4.5}
    assert (tmp_path / "voice_config.json").exists()

    # user edits respected
    voice.VOICE_CONFIG_PATH.write_text(
        json.dumps({"wake_threshold": 0.4, "wake_need": 3,
                    "stt_language": "ur-PK", "ptt_hotkey": "ctrl+alt+f8",
                    "mic_gain_db": 12}),
        encoding="utf-8")
    cfg = voice.load_voice_config()
    assert cfg["wake_threshold"] == 0.4 and cfg["wake_need"] == 3
    assert cfg["stt_language"] == "ur-PK"
    assert cfg["ptt_hotkey"] == "ctrl+alt+f8"
    assert cfg["mic_gain_db"] == 12

    # corrupt file -> honest defaults
    voice.VOICE_CONFIG_PATH.write_text("{not json", encoding="utf-8")
    assert voice.load_voice_config()["wake_threshold"] == 0.15

    # out-of-range -> clamped, not trusted
    voice.VOICE_CONFIG_PATH.write_text(
        json.dumps({"wake_threshold": 5, "wake_need": 0,
                    "mic_gain_db": 99}), encoding="utf-8")
    cfg = voice.load_voice_config()
    assert cfg["wake_threshold"] == 0.95 and cfg["wake_need"] == 1
    assert cfg["mic_gain_db"] == 40.0          # gain bhi clamp hoti hai
    voice.VOICE_CONFIG_PATH.write_text(
        json.dumps({"mic_gain_db": -5}), encoding="utf-8")
    assert voice.load_voice_config()["mic_gain_db"] == 0.0


def test_resolve_wake_settings_cli_beats_config(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "VOICE_CONFIG_PATH",
                        tmp_path / "voice_config.json")
    voice.VOICE_CONFIG_PATH.write_text(
        json.dumps({"wake_threshold": 0.4, "wake_need": 3,
                    "stt_language": "ur-PK", "ptt_hotkey": "f9"}),
        encoding="utf-8")

    # bina CLI -> config ke values (debug defaults yahin rehte hain)
    s = voice.resolve_wake_settings()
    assert s == {"threshold": 0.4, "patience": 3,
                 "language": "ur-PK", "ptt_hotkey": "f9",
                 "gain_db": 20}

    # explicit CLI flags win over config
    s = voice.resolve_wake_settings(0.15, 1, "en-IN")
    assert s["threshold"] == 0.15 and s["patience"] == 1
    assert s["language"] == "en-IN"
    assert s["ptt_hotkey"] == "f9"        # hotkey has no CLI flag


def test_soft_wake_fail_saves_debug_clip(monkeypatch, tmp_path):
    monkeypatch.setattr(voice, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(voice, "transcribe",
                        lambda pcm, rate, lang: ("", lang))

    class _ScriptedStream:
        """Loud speech-like chunks; test ko exception se khatam karta hai."""

        def __init__(self):
            self.reads = 0

        def read(self, chunk, exception_on_overflow=False):
            self.reads += 1
            if self.reads > 200:
                raise RuntimeError("end of scripted stream")
            return b"\x30\x75" * chunk        # constant 30000 = loud

    class _UnsureModel:
        def predict(self, _x):
            return {"hey_jarvis": 0.23}       # soft zone: unsure + loud

    with pytest.raises(RuntimeError, match="end of scripted stream"):
        voice.wait_for_wake(_ScriptedStream(), _UnsureModel(), 16000,
                            threshold=0.9, patience=3, language="en-IN")

    clips = sorted((tmp_path / "debug_clips").glob("soft_*.wav"))
    assert len(clips) == 1
    assert "fail_s0.23" in clips[0].name
    import wave
    with wave.open(str(clips[0]), "rb") as w:
        assert w.getframerate() == 16000
        assert w.getnchannels() == 1


def test_ptt_hotkey_from_config_registered(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace

    registered = {}
    fake_keyboard = SimpleNamespace(
        add_hotkey=lambda key, callback: registered.__setitem__(key, callback)
    )
    monkeypatch.setitem(sys.modules, "keyboard", fake_keyboard)
    monkeypatch.setattr(voice, "VOICE_CONFIG_PATH",
                        tmp_path / "voice_config.json")
    voice.VOICE_CONFIG_PATH.write_text(json.dumps({"ptt_hotkey": "f8"}),
                                       encoding="utf-8")

    assert voice.install_hotkeys("http://127.0.0.1:9", "unused") is True
    assert registered["f8"] is voice.request_ptt          # config-driven PTT
    assert registered["ctrl+alt+t"] is voice.request_ptt  # classic backup
    voice.quit_listener()
    assert voice._CTRL["quit"] is True
    voice._CTRL["quit"] = False


# ------------------------------------------------- STEP 1: gain + youtube
def test_apply_gain_boosts_quiet_and_never_clips(monkeypatch):
    import numpy as np

    # +20 dB = x10 linear
    monkeypatch.setattr(voice, "_GAIN_DB", 20.0)
    monkeypatch.setattr(voice, "_GAIN_FACTOR", 10.0)

    quiet = (np.full(320, 500, dtype=np.int16)).tobytes()
    out = np.frombuffer(voice._apply_gain(quiet), dtype=np.int16)
    assert abs(int(out.max()) - 5000) <= 2        # 10x boost, shape same

    # loud chunk par limiter: 30000 * 10 = 300000 -> 32767 par clip-free ruk
    loud = (np.full(320, 30000, dtype=np.int16)).tobytes()
    out = np.frombuffer(voice._apply_gain(loud), dtype=np.int16)
    assert int(out.max()) <= 32767 and int(out.max()) > 30000

    # silence unchanged, gain 0 = passthrough
    zeros = (np.zeros(320, dtype=np.int16)).tobytes()
    assert voice._apply_gain(zeros) == zeros
    monkeypatch.setattr(voice, "_GAIN_FACTOR", 1.0)
    assert voice._apply_gain(quiet) == quiet

    # set_mic_gain clamp: 99 -> 40, -3 -> 0
    assert voice.set_mic_gain(99) == 40.0
    assert voice.set_mic_gain(-3) == 0.0
    voice.set_mic_gain(0)


def test_youtube_query_strips_filler_multilingual():
    assert voice._youtube_query("play sad song on youtube") == "sad song"
    assert voice._youtube_query("youtube pe sad song chalao") == "sad song"
    assert voice._youtube_query("youtube par gaana lagao") == "gaana"
    assert (voice._youtube_query("play never gonna give you up on youtube")
            == "never gonna give you up")
    assert voice._youtube_query("youtube kholo") == ""   # sirf homepage


def test_youtube_opens_search_url_without_ytdlp(monkeypatch):
    opened = []
    monkeypatch.setattr(voice, "_yt_available", lambda: False)
    monkeypatch.setattr(voice, "_open_url",
                        lambda u: (opened.append(u), True)[1])

    r = voice.local_command("play sad song on youtube", "en-US")
    assert opened and opened[0] == (
        "https://www.youtube.com/results?search_query=sad+song")
    assert "sad song" in r
    # homepage wali command phir bhi homepage kholti hai
    r2 = voice.local_command("youtube kholo", "en-US")
    assert opened[-1] == "https://www.youtube.com"


def test_youtube_opens_first_video_when_ytdlp_available(monkeypatch):
    import threading

    opened = []
    done = threading.Event()

    def fake_open(url):
        opened.append(url)
        if url.startswith("https://www.youtube.com/watch"):
            done.set()
        return True

    monkeypatch.setattr(voice, "_yt_available", lambda: True)
    monkeypatch.setattr(voice, "_yt_first_video_id", lambda q: "dQw4w9WgXcQ")
    monkeypatch.setattr(voice, "_open_url", fake_open)

    r = voice.local_command("youtube pe sad song chalao", "en-US")
    assert "sad song" in r                      # jawab turant (bina ruke)
    # pehle search URL TURANT (0s) — user ko results dikhte hain
    assert opened[0] == (
        "https://www.youtube.com/results?search_query=sad+song")
    # phir thread me seedha video tab (gaana khud chal jaye)
    assert done.wait(2.0)
    assert opened[1] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
