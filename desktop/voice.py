"""JARVIS X â€” always-on "Hey Jarvis" voice listener.

How it works
------------
1. The wake word ("hey_jarvis") is detected **locally** with openWakeWord /
   onnxruntime. Nothing is sent anywhere until the wake word is heard.
2. Your command is recorded, transcribed with the free Google Web Speech API
   (this part DOES use the internet â€” see limits below).
3. The transcript is POSTed to the JARVIS X backend, which runs it through the
   normal orchestrator: injection guard, RBAC, approval gates, audit log and
   emergency stop all still apply.
4. The reply is spoken back with the Windows text-to-speech voices installed
   on this PC (fully offline).

Honest limits â€” also documented in docs/KNOWN_GAPS.md
-----------------------------------------------------
* Wake-word detection: 100% local, offline, no account, no key.
* Transcription: free Google Web Speech API â€” needs internet, and the audio
  leaves this machine. Roman Urdu is NOT supported by any free recognizer:
  speak English (--lang en-US, default) or Urdu (--lang ur-PK), or type Roman
  Urdu in the web app instead.
* The backend must be running and this machine must be paired
  (``python agent.py --pair``) or the listener cannot answer.
* Speaker playback uses Windows System.Speech voices; if no voice is
  installed nothing is spoken (the reply is printed instead).

Usage
-----
  python voice.py --self-test          # check everything without listening
  python voice.py                      # listen forever
  python voice.py --lang ur-PK         # transcribe Urdu speech
  python agent.py --voice              # same thing, via the agent
"""
from __future__ import annotations

import argparse
import base64
import json
import logging
import os
import queue
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from datetime import datetime
from pathlib import Path

import locks
import whatsapp as wa_flow   # Phase 3: local WhatsApp approval-send flow

IS_WINDOWS = sys.platform == "win32"

# Kept alive for the whole process so the OS cannot drop the lock.
_LOCK_HANDLE = None
WAKE_WORD = "hey_jarvis"
# A wake hit must also be AUDIBLE: the model occasionally fires 0.9+ on
# near-silence (fan hum), which then records nothing and loops.
# 50 (pehle 100): live capture me user ka asli "hi Jarvis" 91 RMS par
# 0.35 score ke saath aaya aur gate 100 ne block kar diya tha. Room noise
# floor 1-30 hai, isliye 50 phir bhi use reject karta hai.
WAKE_MIN_RMS = 50.0
# Soft wake: user "hey" ki jagah "hi Jarvis" bolta hai — hey_jarvis model
# uspar sirf 0.10-0.35 deta hai. Jab audio LOUD ho aur model bhi thoda
# sure ho, toh 3.5s audio lo aur STT se pucho ke "jarvis" bola ya nahi
# (live capture me STT ne "hi Jarvis WhatsApp on karo" 3 baar saaf suna).
# Agar "jarvis" transcript me hai -> wake confirmed, bina model score ke.
WAKE_SOFT_SCORE = 0.08    # room noise 0.03-0.05; user ke "hi jarvis" 0.13+
WAKE_SOFT_RMS = 80.0
SOFT_SECONDS = 4.0
SOFT_COOLDOWN = 5.0     # background speech par STT ka na pegaalna
WAKE_TEXT_PATTERNS = ("jarvis",
                      "\u062c\u0627\u0631\u0648",   # Urdu "jaro..."
                      "\u062c\u0631\u0648")
# A healthy mic never returns exact zeros (quiet room still measures
# RMS 1-5 from ADC noise). Sustained digital silence means the endpoint
# handle went stale (device change, sleep resume) â€” reopen the stream.
MIC_STALL_SECONDS = 8.0


class MicStalled(RuntimeError):
    """The microphone stream is returning digital silence."""
SAMPLE_RATE = 16000          # openWakeWord expects 16 kHz
CHUNK = 1280                 # 80 ms @ 16 kHz â€” the frame size it wants

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [voice] %(message)s",
)
logger = logging.getLogger("jarvis.voice")

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "JarvisX"


def _ensure_file_logging() -> None:
    """Always log to %LOCALAPPDATA%/JarvisX/voice.log.

    The Startup entry runs us under pythonw.exe (no stderr), and when the
    boot script launches us through the venv shim the child's std handles
    may not inherit the redirected files â€” either way console logs vanish
    and the listener becomes a black box. A file handler always works.
    """
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(CONFIG_DIR / "voice.log", encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s [voice] %(message)s"))
        logger.addHandler(handler)
        # propagate stays on: interactive runs still mirror logs to stderr
    except Exception:  # noqa: BLE001 â€” logging must never break listening
        pass


_ensure_file_logging()


# ------------------------------------------------- live controls (spec §4/§19)
# Tray + global hotkeys make the listener controllable WITHOUT the AI:
#   Ctrl+Alt+M          mute / unmute the mic
#   Ctrl+Alt+T / F8     push-to-talk (next command needs no wake word)
#   Ctrl+Alt+S          stop current speech playback
#   Ctrl+Alt+Shift+E    emergency stop (ACTIVATE only — unlock = dashboard)
# Everything degrades honestly: missing lib -> logged once, loop keeps running.
_CTRL = {"muted": False, "ptt": False, "quit": False}
HISTORY_PATH = CONFIG_DIR / "voice_history.jsonl"
_TRAY_REF: dict = {}
_SPEECH_LOCK = threading.Lock()
_SPEECH_PROCESS: subprocess.Popen | None = None

# --------------------------------------------------- latency instrumentation
# Har command ke stages ms me measure karke ek structured log line:
#   latency: wake=180ms stt=720ms dispatch=12ms ack=240ms e2e=1150ms [..]
# Targets (guarantee nahi, spec se): wake<500 · stt<1500 · ack<1000 ·
# local dispatch<500. `_LAT` har command par clear hoti hai.
LATENCY_TARGETS_MS: dict[str, float] = {
    "wake": 500.0,        # wake accept -> chime
    "stt": 1500.0,        # capture end -> transcript ready
    "ack": 1000.0,        # samajhne -> ack ki pehli awaaz (call-start proxy)
    "dispatch": 500.0,    # local registry command ka execution time
}
_LAT: dict[str, float] = {}
_T0: float | None = None     # wake/PTT accept anchor (e2e ke liye)
_REPLY_Q: "deque[tuple[str, str, float, float]]" = deque()
# (orig_text, reply, t0_anchor, server_ms)


def _latency_set(stage: str, ms: float) -> None:
    _LAT[stage] = ms


def _latency_ms_since(t_start: float) -> float:
    return (time.perf_counter() - t_start) * 1000.0


def _log_latency() -> None:
    """Ek honest log line — jo stage measure hua wahi, verdict targets se."""
    if not _LAT:
        return
    parts: list[str] = []
    verdicts: list[str] = []
    for name, ms in _LAT.items():
        parts.append(f"{name}={ms:.0f}ms")
        target = LATENCY_TARGETS_MS.get(name)
        if target is not None:
            verdicts.append(f"{name} {'OK' if ms <= target else 'FAIL'}"
                            f"(target {target:.0f})")
    logger.info("latency: %s [%s]", " ".join(parts),
                " ".join(verdicts) if verdicts else "no targets")
    _LAT.clear()


def toggle_mute() -> None:
    _CTRL["muted"] = not _CTRL["muted"]
    state = "MUTED" if _CTRL["muted"] else "live"
    logger.info("mic %s (hotkey/tray)", state)
    print(f"[mic {state}]")


def request_ptt() -> None:
    if _CTRL["muted"]:
        logger.info("push-to-talk ignored - mic is muted")
        return
    stop_speaking()     # dabate hi jo bol rahi hai TTS ruk jaye
    _CTRL["ptt"] = True
    logger.info("push-to-talk armed - next cycle records without wake word")


def quit_listener() -> None:
    _CTRL["quit"] = True
    logger.info("quit requested (tray)")
    icon = _TRAY_REF.get("icon")
    if icon is not None:
        try:
            icon.stop()
        except Exception:  # noqa: BLE001 — icon thread already gone
            pass


def stop_speaking() -> bool:
    """Bol rahi TTS roko (engine + legacy dono) — True agar kuch ruka."""
    stopped = False
    engine = _ENGINE
    if engine is not None and engine.stop():
        stopped = True
    with _SPEECH_LOCK:
        process = _SPEECH_PROCESS
        if process is not None and process.poll() is None:
            try:
                process.terminate()
                stopped = True
            except OSError as exc:
                logger.warning("could not stop speech playback: %s", exc)
    if stopped:
        logger.info("speech playback stopped by user")
    return stopped


def post_emergency_stop(server: str, token: str,
                        reason: str = "desktop hotkey") -> str:
    """Activate emergency stop on the server — returns an HONEST result.

    Never claims success: a failed call returns the failure text so the
    user hears/sees exactly what happened (spec §19/§20).
    """
    url = f"{server.rstrip('/')}/api/v1/agents/emergency-stop/agent"
    payload = json.dumps({"reason": reason}).encode("utf-8")
    req = urllib.request.Request(
        url, data=payload, method="POST",
        headers={"Content-Type": "application/json",
                 "X-Agent-Token": token},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = json.loads(resp.read().decode("utf-8") or "{}")
        return f"EMERGENCY STOP ACTIVE — {body.get('note', 'locked')}"
    except Exception as exc:  # noqa: BLE001 — hotkey must never crash loop
        logger.error("emergency stop failed: %s", exc)
        return f"Emergency stop FAILED: {exc}"


def record_command_history(text: str, reply: str = "") -> None:
    """Append heard command to voice_history.jsonl (spec §4 history)."""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        row = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "command": text[:500],
            "reply": (reply or "")[:500],
        }
        with HISTORY_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001 — history must never break listening
        pass


def show_history(limit: int = 20) -> int:
    if not HISTORY_PATH.exists():
        print("No voice commands yet.")
        return 0
    lines = HISTORY_PATH.read_text(encoding="utf-8").splitlines()[-limit:]
    for line in lines:
        try:
            row = json.loads(line)
            print(f"{row.get('ts', '?')}  > {row.get('command', '')}")
        except Exception:  # noqa: BLE001 — skip corrupt lines
            continue
    return 0


def install_hotkeys(server: str, token: str,
                    ptt_hotkey: str | None = None) -> bool:
    """Global hotkeys via `keyboard`. Missing lib -> honest False."""
    try:
        import keyboard
    except Exception as exc:  # noqa: BLE001
        logger.warning("hotkeys unavailable (%s)", exc)
        return False
    if ptt_hotkey is None:
        ptt_hotkey = load_voice_config()["ptt_hotkey"]
    try:
        keyboard.add_hotkey("ctrl+alt+m", toggle_mute)
        keyboard.add_hotkey("ctrl+alt+t", request_ptt)
        if ptt_hotkey and ptt_hotkey != "ctrl+alt+t":
            keyboard.add_hotkey(ptt_hotkey, request_ptt)
        keyboard.add_hotkey("ctrl+alt+s", stop_speaking)

        def _estop() -> None:
            result = post_emergency_stop(server, token, "keyboard hotkey")
            logger.info("%s", result)
            print(result)

        keyboard.add_hotkey("ctrl+alt+shift+e", _estop)
        extra = "" if ptt_hotkey in ("", "ctrl+alt+t") else (
            " · " + ptt_hotkey.upper() + " talk")
        logger.info("hotkeys armed: Ctrl+Alt+M mute · Ctrl+Alt+T talk%s · "
                    "Ctrl+Alt+S stop speech · "
                    "Ctrl+Alt+Shift+E emergency stop", extra)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("hotkey registration failed (%s)", exc)
        return False


def start_tray(server: str, token: str, ptt_hotkey: str | None = None) -> bool:
    """System-tray icon (pystray): mute / PTT / e-stop / dashboard / quit."""
    try:
        import threading
        import webbrowser

        import pystray
        from PIL import Image, ImageDraw
    except Exception as exc:  # noqa: BLE001
        logger.warning("tray unavailable (%s)", exc)
        return False
    if ptt_hotkey is None:
        ptt_hotkey = load_voice_config()["ptt_hotkey"]
    try:
        img = Image.new("RGB", (64, 64), (17, 24, 39))
        d = ImageDraw.Draw(img)
        d.ellipse((4, 4, 60, 60), fill=(34, 211, 238))
        d.ellipse((17, 17, 47, 47), fill=(17, 24, 39))
        d.rectangle((29, 23, 35, 41), fill=(34, 211, 238))

        def _estop(icon, item) -> None:  # noqa: ANN001 — pystray signature
            logger.info("%s", post_emergency_stop(server, token, "tray menu"))

        def _mute_title(_item=None) -> str:
            # pystray evaluates a callable menu title as self._text(self)
            # — it passes the MenuItem, so accept (and ignore) it.
            # (Observed crash 2026-12-15: TypeError taking 0 args.)
            return "Unmute mic" if _CTRL["muted"] else "Mute mic"

        def _dashboard(icon, item) -> None:  # noqa: ANN001
            webbrowser.open("http://localhost:3000/dashboard")

        def _quit(icon, item) -> None:  # noqa: ANN001
            quit_listener()

        menu = pystray.Menu(
            pystray.MenuItem(_mute_title,
                             lambda icon, item: toggle_mute()),
            pystray.MenuItem(
                "Push to talk now (Ctrl+Alt+T"
                + ("" if ptt_hotkey in ("", "ctrl+alt+t")
                   else " / " + ptt_hotkey.upper()) + ")",
                lambda icon, item: request_ptt()),
            pystray.MenuItem("Stop speaking (Ctrl+Alt+S)",
                             lambda icon, item: stop_speaking()),
            pystray.MenuItem("Pause speaking",
                             lambda icon, item: _tts_engine_call("pause")),
            pystray.MenuItem("Resume speaking",
                             lambda icon, item: _tts_engine_call("resume")),
            pystray.MenuItem("Voice faster",
                             lambda icon, item: _tts_bump("rate", +1)),
            pystray.MenuItem("Voice slower",
                             lambda icon, item: _tts_bump("rate", -1)),
            pystray.MenuItem("Volume up",
                             lambda icon, item: _tts_bump("volume", +10)),
            pystray.MenuItem("Volume down",
                             lambda icon, item: _tts_bump("volume", -10)),
            pystray.MenuItem("Emergency stop (Ctrl+Alt+Shift+E)", _estop),
            pystray.MenuItem("Open dashboard", _dashboard),
            pystray.MenuItem("Quit", _quit),
        )
        icon = pystray.Icon("jarvis_x", img, "JARVIS X", menu)
        _TRAY_REF["icon"] = icon
        threading.Thread(target=icon.run, daemon=True).start()
        logger.info("tray icon started")
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("tray start failed (%s)", exc)
        return False


# ------------------------------------------------------------------ config
def load_config() -> dict:
    """Read the pairing written by agent.py (no import coupling)."""
    path = CONFIG_DIR / "agent.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 â€” missing/corrupt config is normal
        logger.warning("no usable agent config (%s)", exc)
        return {}


# ---------------------------------------------------------- voice config
# %LOCALAPPDATA%/JarvisX/voice_config.json - wake/STT debug knobs.
# Pehli load par defaults isi file me likh jate hain taake aap edit kar
# sakein (hardcode nahi). CLI flags (--threshold/--patience/--lang) config
# ko override karte hain.
VOICE_CONFIG_PATH = CONFIG_DIR / "voice_config.json"
VOICE_CONFIG_DEFAULTS: dict = {
    "wake_threshold": 0.15,   # debug: 0.25 se aasaan (score 0.00 reh jata tha)
    "wake_need": 1,           # debug: 1 hit hi kaafi (pehle 2 in 2.5s)
    "stt_language": "en-IN",  # South Asian accent par Google ka behtar model
    "ptt_hotkey": "f8",       # wake word ke bagair direct test
    "mic_gain_db": 20,        # software gain (dB) — halki awaaz bhi pakadne
                              # ke liye; Windows input boost se alag, clip nahi
                              # hota (per-chunk limiter). 0 = band.
    "mic_device": "",         # device selection: "" = auto (default input
                              # probe), ya index ("1") ya name substring
                              # ("Conexant") — self-test --list-mics se dekhein
    "endpoint_pre_s": 5.0,    # wake/chime ke baad command shuru hone ka wait
                              # (spec: user ruk jaye to 3-5s)
    "endpoint_fluent_s": 1.0, # fluent command ke baad itni rukawat = complete
                              # (spec: command pura lage to 1 second)
    "endpoint_pause_s": 4.5,  # fragmented/short speech → pause ka max wait
                              # (spec: beech me ruk jaun to 3-5 second)
}


def load_voice_config() -> dict:
    """voice_config.json (missing -> defaults likh do; corrupt -> defaults)."""
    cfg = dict(VOICE_CONFIG_DEFAULTS)
    try:
        if VOICE_CONFIG_PATH.exists():
            data = json.loads(VOICE_CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for key in VOICE_CONFIG_DEFAULTS:
                    if key in data:
                        cfg[key] = data[key]
        else:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            VOICE_CONFIG_PATH.write_text(
                json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
            logger.info("voice config written: %s", VOICE_CONFIG_PATH)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("voice config unreadable (%s) - using defaults", exc)
    try:
        cfg["wake_threshold"] = max(0.05, min(0.95, float(cfg["wake_threshold"])))
    except (TypeError, ValueError):
        cfg["wake_threshold"] = VOICE_CONFIG_DEFAULTS["wake_threshold"]
    try:
        cfg["wake_need"] = max(1, min(5, int(cfg["wake_need"])))
    except (TypeError, ValueError):
        cfg["wake_need"] = VOICE_CONFIG_DEFAULTS["wake_need"]
    cfg["stt_language"] = str(cfg.get("stt_language") or "").strip()[:16] or "en-IN"
    cfg["ptt_hotkey"] = str(cfg.get("ptt_hotkey") or "").strip().lower()[:24] or "f8"
    try:
        cfg["mic_gain_db"] = max(0.0, min(40.0, float(cfg["mic_gain_db"])))
    except (TypeError, ValueError):
        cfg["mic_gain_db"] = VOICE_CONFIG_DEFAULTS["mic_gain_db"]
    cfg["mic_device"] = str(cfg.get("mic_device") or "").strip()[:80]
    for key, lo, hi in (("endpoint_pre_s", 2.0, 8.0),
                        ("endpoint_fluent_s", 0.5, 3.0),
                        ("endpoint_pause_s", 2.0, 6.0)):
        try:
            cfg[key] = max(lo, min(hi, float(cfg[key])))
        except (TypeError, ValueError):
            cfg[key] = VOICE_CONFIG_DEFAULTS[key]
    # pause hamesha fluent se kam se kam 0.5s zyada ho (warna fragmented
    # speech bhi 1s me kat jati).
    cfg["endpoint_pause_s"] = max(cfg["endpoint_pause_s"],
                                  cfg["endpoint_fluent_s"] + 0.5)
    return cfg


def resolve_wake_settings(threshold=None, patience=None, lang: str = "") -> dict:
    """CLI (jab diya) > voice_config.json > built-in defaults."""
    cfg = load_voice_config()
    return {
        "threshold": (float(threshold) if threshold is not None
                      else cfg["wake_threshold"]),
        "patience": int(patience) if patience is not None else cfg["wake_need"],
        "language": lang or cfg["stt_language"],
        "ptt_hotkey": cfg["ptt_hotkey"],
        "gain_db": cfg["mic_gain_db"],
    }


# ------------------------------------------------------------------ audio
# Software gain (voice_config.json `mic_gain_db`) — Windows input boost se
# alag, pure PCM par lagta hai (wake model + STT dono ko milta hai).
# Per-chunk limiter: kabhi clip nahi hota, sirf halki awaaz upar jati hai.
_GAIN_DB = 0.0
_GAIN_FACTOR = 1.0
_YT_THREAD: "threading.Thread | None" = None  # --text one-shot join ke liye


def set_mic_gain(db: float) -> float:
    """Gain set karo (dB) — 0 se 40 ke beech. Returns applied dB."""
    global _GAIN_DB, _GAIN_FACTOR
    try:
        db = max(0.0, min(40.0, float(db)))
    except (TypeError, ValueError):
        db = 0.0
    _GAIN_DB = db
    _GAIN_FACTOR = 10.0 ** (db / 20.0) if db > 0 else 1.0
    return db


def _apply_gain(pcm: bytes) -> bytes:
    """Chunk par software gain — peak 32767 par ruk kar clip bachata hai."""
    if _GAIN_FACTOR <= 1.0 or not pcm:
        return pcm
    import numpy as np

    a = np.frombuffer(pcm, dtype=np.int16)
    if a.size == 0:
        return pcm
    peak = int(np.max(np.abs(a.astype(np.int32))))
    if peak == 0:
        return pcm
    f = min(_GAIN_FACTOR, 32767.0 / peak)
    if f <= 1.001:
        return pcm
    return (a.astype(np.float32) * f).round().astype(np.int16).tobytes()


def _rms(pcm: bytes) -> float:
    if not pcm:
        return 0.0
    import numpy as np

    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    if a.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(a * a)))


def _to_16k(pcm: bytes, rate: int) -> "object":
    """Wake-word input must be 16 kHz; the mic may have opened at another rate."""
    import numpy as np

    x = np.frombuffer(pcm, dtype=np.int16)
    if rate == SAMPLE_RATE or x.size == 0:
        return x
    src = x.astype(np.float32)
    n_out = max(1, int(round(src.size * SAMPLE_RATE / rate)))
    out = np.interp(np.linspace(0, src.size - 1, n_out), np.arange(src.size), src)
    return out.astype(np.int16)


def _input_devices(pa) -> list[int]:
    out = []
    for i in range(pa.get_device_count()):
        try:
            d = pa.get_device_info_by_index(i)
        except Exception:  # noqa: BLE001
            continue
        if int(d.get("maxInputChannels", 0) or 0) > 0:
            out.append(i)
    return out


def _mic_live(pa, idx: int, seconds: float = 1.5) -> bool:
    """True when device `idx` actually delivers signal, not digital zeros.

    This machine's DEFAULT input endpoint gets wedged when a process is
    killed while holding the mic: it opens fine but returns exact zeros
    forever, while ANOTHER endpoint of the same physical mic reads normal
    levels (observed 2026-12-16: default peak=1, device 5 peak=32426).
    Probe before trusting a device so Jarvis never goes deaf silently.
    """
    import pyaudio

    import numpy as np

    try:
        s = pa.open(format=pyaudio.paInt16, channels=1, rate=SAMPLE_RATE,
                    input=True, frames_per_buffer=CHUNK,
                    input_device_index=idx)
    except Exception:  # noqa: BLE001 — unsupported rate, busy, etc.
        return False
    peak = 0
    end = time.time() + seconds
    try:
        while time.time() < end:
            arr = np.frombuffer(
                s.read(CHUNK, exception_on_overflow=False), dtype=np.int16)
            if arr.size:
                peak = max(peak, int(np.max(np.abs(arr))))
    except Exception as exc:  # noqa: BLE001
        # never fail silently — an invisible probe bug once made every
        # device look dead (NameError on np), starving the mic for hours.
        logger.debug("mic probe read failed on device %s: %s", idx, exc)
        return False
    finally:
        try:
            s.close()
        except Exception:  # noqa: BLE001
            pass
    # ambient noise on a live mic measures >= ~50; the wedged endpoint
    # reads exact 0/1 no matter how loud the room is.
    return peak >= 10


def open_mic():
    """Open a WORKING microphone, preferring 16 kHz and the default input.

    Falls back endpoint-by-endpoint when the default reads zeros (see
    _mic_live) — logs which device was picked.
    """
    import pyaudio

    pa = pyaudio.PyAudio()
    try:
        dev_rate = int(pa.get_default_input_device_info().get("defaultSampleRate", 0))
    except Exception:  # noqa: BLE001 — no default device info
        dev_rate = 0
    try:
        default_idx = int(pa.get_default_input_device_info().get("index", -1))
    except Exception:  # noqa: BLE001
        default_idx = -1

    order: list[int] = []
    # Device selection (Phase 2): voice_config.json -> mic_device
    # ("" = auto, ya index "1", ya name substring "Conexant").
    # Preferred device bhi _mic_live probe se hi guzarta hai — dead
    # device par auto-fallback.
    try:
        pref = str(load_voice_config().get("mic_device", "")).strip()
    except Exception:  # noqa: BLE001 — config must never block the mic
        pref = ""
    if pref:
        if pref.lstrip("-").isdigit():
            idx = int(pref)
            if 0 <= idx < pa.get_device_count():
                order.append(idx)
        else:
            needle = pref.lower()
            for i in _input_devices(pa):
                try:
                    name = str(pa.get_device_info_by_index(i).get("name", ""))
                except Exception:  # noqa: BLE001
                    continue
                if needle in name.lower():
                    order.append(i)
        if order:
            logger.info("mic device preference %r -> candidate(s) %s",
                        pref, order)
        else:
            logger.warning("mic_device %r matched nothing — auto probe",
                           pref)
    if default_idx >= 0 and default_idx not in order:
        order.append(default_idx)
    order.extend(i for i in _input_devices(pa) if i not in order)

    chosen = -1
    for idx in order:
        if _mic_live(pa, idx):
            chosen = idx
            break

    stream = None
    rate = 0
    for candidate in [SAMPLE_RATE, dev_rate, 44100, 48000]:
        if not candidate:
            continue
        try:
            kwargs: dict = dict(
                format=pyaudio.paInt16, channels=1, rate=int(candidate),
                input=True, frames_per_buffer=CHUNK)
            if chosen >= 0:
                kwargs["input_device_index"] = chosen
            stream = pa.open(**kwargs)
            rate = int(candidate)
            break
        except Exception as exc:  # noqa: BLE001 — device may not support rate
            logger.debug("mic refused %s Hz (%s)", candidate, exc)
    if stream is None:
        pa.terminate()
        raise RuntimeError("no microphone could be opened")
    if chosen >= 0 and chosen != default_idx:
        logger.warning(
            "default mic reads zeros — falling back to input device %d",
            chosen)
    try:
        dev_name = (pa.get_device_info_by_index(chosen).get("name", "?")
                    if chosen >= 0 else "default input")
    except Exception:  # noqa: BLE001
        dev_name = "unknown"
    logger.info("mic device: %s @ %d Hz (index %d)", dev_name, rate, chosen)
    return pa, stream, rate


def _drain(stream, seconds: float) -> bytes:
    """Throw away audio, but RETURN it (callers keep it as recording prefix)."""
    chunks: list[bytes] = []
    end = time.time() + seconds
    total = 0
    while time.time() < end:
        try:
            chunk = stream.read(CHUNK, exception_on_overflow=False)
        except Exception:  # noqa: BLE001
            break
        chunks.append(chunk)
        total += len(chunk)
        # Safety cap: a real mic delivers ~2KB per 80ms (~96KB over 3s).
        # A stream that returns INSTANTLY (fake/test, or a bad driver)
        # would otherwise balloon RAM in this tight wall-clock loop.
        if total > 8 * 1024 * 1024:
            break
    return b"".join(chunks)


def _warmup(stream, rate: int, max_seconds: float = 30.0) -> None:
    """Read away the digital silence a fresh WASAPI stream delivers.

    On this machine a newly opened input stream returns exact zeros for
    ~20-30s while the audio engine ramps up (observed: playback during
    that window registered as 'loudest 0'). A healthy mic never reads
    true zero â€” ADC noise measures RMS 1-5 â€” so the first non-zero chunk
    means real audio is flowing.
    """
    end = time.time() + max_seconds
    while time.time() < end:
        try:
            pcm = stream.read(CHUNK, exception_on_overflow=False)
        except Exception:  # noqa: BLE001
            return
        if _rms(pcm) > 0.0:
            return
    logger.warning("mic still silent after %.0fs warm-up", max_seconds)


def record_command(stream, rate: int, *, noise: float, prefix: bytes = b"",
                   max_seconds: float = 8.0,
                   silence_seconds: float | None = None,
                   pause_fluent: float | None = None,
                   pause_max: float | None = None,
                   pre_wait: float | None = None) -> tuple[bytes, float]:
    """Phase-2 capture: record until the speaker pauses (adaptive endpoint).

    `prefix` (wake tail + calibration + chime ring-down) is prepended so
    no audio is ever lost; `noise` comes from the wake scan and sets the
    speech threshold. Returns (audio, seconds_of_detected_speech).

    Adaptive endpoint (spec): command FLUENT lage (>=0.5s continuous run
    aur >=0.6s total speech) toh bas 1s rukawat = complete; warna (short
    ya fragmented — beech me ruk gaye) pause_max tak wait (3-5s range).
    Wake ke baad command shuru hone tak pre_wait (3-5s) ka window.
    `silence_seconds` = legacy param (tests/purane callers) — dono
    pauses usi value par set kar deta hai.

    The floor is 60 (not 150): this mic delivers a speaking voice at
    RMS ~50-200 (measured from saved wake WAVs 2026-12-15 — a command
    with per-second RMS 49/46/201/70 only crossed 150 for 0.3s, which
    then skipped STT entirely and the command was silently lost).
    Ambient noise on the same mic measures RMS 4-30, so 60 still clears
    the room.
    """
    if pause_fluent is None or pause_max is None or pre_wait is None:
        cfg = load_voice_config()
        pause_fluent = cfg["endpoint_fluent_s"] if pause_fluent is None else pause_fluent
        pause_max = cfg["endpoint_pause_s"] if pause_max is None else pause_max
        pre_wait = cfg["endpoint_pre_s"] if pre_wait is None else pre_wait
    if silence_seconds is not None:        # legacy override
        pause_fluent = pause_max = float(silence_seconds)
    pause_max = max(pause_max, pause_fluent + 0.5)
    threshold = max(60.0, noise * 3.0)
    frames: list[bytes] = [prefix] if prefix else []
    t0 = time.time()
    started = False
    silent = 0.0
    pre = 0.0
    speech_seconds = 0.0
    cur_run = 0.0
    longest_run = 0.0
    while time.time() - t0 < max_seconds:
        pcm = _apply_gain(stream.read(CHUNK, exception_on_overflow=False))
        frames.append(pcm)
        dt = CHUNK / float(rate)
        if _rms(pcm) >= threshold:
            started = True
            silent = 0.0
            speech_seconds += dt
            cur_run += dt
            if cur_run > longest_run:
                longest_run = cur_run
        else:
            cur_run = 0.0
            if started:
                silent += dt
                fluent = longest_run >= 0.5 and speech_seconds >= 0.6
                limit = pause_fluent if fluent else pause_max
                if silent >= limit:
                    _latency_set("endpoint", silent * 1000.0)
                    break
            else:
                pre += dt
                if pre >= pre_wait:
                    break                 # wake ke baad kuch bola hi nahi
    return b"".join(frames), speech_seconds


# --------------------------------------------------------------- wake word
def load_wake_model():
    """Download the model on first run, then load it with ONNX Runtime."""
    import openwakeword
    from openwakeword import Model
    from openwakeword.utils import download_models

    models_dir = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
    if not (models_dir / "hey_jarvis_v0.1.onnx").exists():
        logger.info("downloading wake-word model (one time)â€¦")
        download_models(["hey_jarvis"])
    return Model(wakeword_models=[WAKE_WORD], inference_framework="onnx")


def _score(scores, key: str) -> float:
    """openWakeWord returns {model_name: float}; stay tolerant of shapes."""
    if not isinstance(scores, dict):
        return 0.0
    val = scores.get(key, 0.0)
    if isinstance(val, (list, tuple)):
        return float(max(val)) if val else 0.0
    if isinstance(val, dict):
        return _score(val, key)
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


def _strip_wake_phrase(text: str) -> str:
    """Wake phrase hata kar sirf command wapas karo.

    'hi Jarvis WhatsApp on kolo' -> 'WhatsApp on kolo'. Urdu-script wake
    words ('\u062c\u0627\u0631\u0648...' / '\u062c\u0631\u0648...') bhi
    handle hote hain kyunki STT ur-PK me Urdu script lauta sakta hai.
    """
    m = re.search(r"(jarvis|\u062c\u0627\u0631\u0648\w*|\u062c\u0631\u0648\w*)",
                  text or "", flags=re.I)
    if not m:
        return (text or "").strip()
    return text[m.end():].lstrip(" ,\u060c.!?\u061b-")


def wait_for_wake(stream, model, rate: int, threshold: float,
                  patience: int, language: str = "en-US",
                  ) -> tuple[bool, float, bytes, str, str]:
    """Block until the wake word is heard `patience` times.

    Returns (detected, ambient_noise, pre_pcm, pre_text, pre_lang).
    ``pre_pcm``/``pre_text`` come from the soft STT-verified path (empty
    for a model-only wake): pre_pcm is the audio around the wake phrase
    (prepended to record_command so no audio is lost), pre_text is the
    command already transcribed WITH the wake phrase — when present the
    caller skips recording and STT entirely. The ambient floor is the median
    RMS of the last ~48s of scanning â€” measured BEFORE the user starts
    their command, it can never be inflated by the command itself the
    way a post-wake calibration pass does (observed: calibration landed
    on the first words of the command, threshold tripled, and the whole
    utterance registered as 0.0s of speech).

    Diagnostics: the best score seen is logged every few seconds, so a
    listener that "never triggers" shows in voice.log whether the mic is
    silent, the model is unsure, or the threshold is simply too high.

    Hits are counted in a sliding ~2.5s window instead of strictly
    back-to-back: Windows mic buffers drop frames between speech chunks,
    so a clear "Hey Jarvis" would score 0.98 on one frame and 0.0 on the
    next and never satisfy consecutive patience.
    """
    window = max(patience, int(2.5 * rate / CHUNK))   # chunks per ~2.5s
    hits: deque[bool] = deque(maxlen=window)
    recent_rms: deque[float] = deque(maxlen=max(1, int(1.0 * rate / CHUNK)))
    noise_floor: deque[float] = deque(maxlen=600)     # last ~48s of room
    chunks = 0
    best = 0.0
    best_rms = 0.0
    zeros = 0
    stall_chunks = max(1, int(MIC_STALL_SECONDS * rate / CHUNK))
    log_every = max(1, int(5 * rate / CHUNK))
    buf: deque[bytes] = deque(maxlen=max(1, int(3.0 * rate / CHUNK)))
    soft_until = 0.0
    while True:
        pcm = _apply_gain(stream.read(CHUNK, exception_on_overflow=False))
        # Background reply aa gaya? Wake scan ke beech me hi bol do
        # (mic isi thread par hai — drain safe) aur phir se scan karo.
        if _REPLY_Q:
            _flush_replies(stream)
        buf.append(pcm)
        score = _score(model.predict(_to_16k(pcm, rate)), WAKE_WORD)
        rms = _rms(pcm)
        if rms == 0.0:
            zeros += 1
            if zeros >= stall_chunks:
                raise MicStalled(
                    f"mic silent for {MIC_STALL_SECONDS:.0f}s (digital zeros)")
        else:
            zeros = 0
        recent_rms.append(rms)
        noise_floor.append(rms)
        chunks += 1
        if score > best:
            best = score
        if rms > best_rms:
            best_rms = rms
        if chunks % log_every == 0:
            logger.info("wake scan: best score %.2f, loudest %.0f (threshold %.2f, need %d in %.1fs)",
                        best, best_rms, threshold, patience, window * CHUNK / rate)
            best = 0.0
            best_rms = 0.0
        # The model scores with ~1s of buffer lag, so the phrase's energy
        # is often gone from the current chunk by the time the score peaks
        # â€” gate on the loudest level seen in the last second instead.
        audible = max(recent_rms) if recent_rms else 0.0
        hits.append(score >= threshold and audible >= WAKE_MIN_RMS)
        if score >= threshold:
            logger.info("wake hit: score %.2f, loudest %.0f in 1s (min %.0f)",
                        score, audible, WAKE_MIN_RMS)
        if sum(hits) >= patience:
            # Median of the recent room = true noise floor (the wake
            # phrase itself is a tiny minority of the window).
            noise = (sorted(noise_floor)[len(noise_floor) // 2]
                     if noise_floor else 0.0)
            logger.info("wake accepted (ambient noise floor %.0f)", noise)
            return True, noise, b"", "", ""
        # --- soft wake: model unsure, but the speech is LOUD ----------
        if (score >= WAKE_SOFT_SCORE and audible >= WAKE_SOFT_RMS
                and time.time() >= soft_until):
            soft_until = time.time() + SOFT_COOLDOWN
            pre = list(buf)
            extra: list[bytes] = []
            for _ in range(max(1, int(SOFT_SECONDS * rate / CHUNK))):
                try:
                    extra.append(_apply_gain(
                        stream.read(CHUNK, exception_on_overflow=False)))
                except Exception:  # noqa: BLE001 — a hiccup must not kill the loop
                    break
            audio = b"".join(pre + extra)
            try:
                heard, hlang = transcribe(audio, rate, language)
            except Exception as exc:  # noqa: BLE001 — network down: keep scanning
                logger.info("soft wake STT unavailable: %s", exc)
                heard, hlang = "", ""
            logger.info("soft wake attempt: score %.2f, STT (%s): %r",
                        score, hlang, heard)
            low = heard.lower()
            if any(p in low for p in WAKE_TEXT_PATTERNS):
                noise = (sorted(noise_floor)[len(noise_floor) // 2]
                         if noise_floor else 0.0)
                cmd = _strip_wake_phrase(heard)
                if len(cmd) < 3:
                    cmd = ""     # sirf wake-word bola: agla command record karo
                logger.info("soft wake accepted via STT (ambient %.0f, cmd=%r)",
                            noise, cmd)
                return True, noise, audio, cmd, hlang
            # fail (STT khali ya "jarvis" nahi suna) -> clip taake sun sake
            _save_debug_clip(audio, rate, f"fail_s{score:.2f}")
            # "jarvis" nahi suna -> background speech, scanning jaari rakho.


# ------------------------------------------------------------- speech out
# ---------------------------------------------------------- TTS engine
# Persistent PowerShell SAPI engine — ONE process for the whole session,
# har reply par naya PS process (~1-2s) nahi. Line protocol (stdin ->
# stdout, ek response line per command), payload base64 (encoding safe):
#   SAY <base64>  -> "SAYING <state>" | "ERR ..."
#   STATE         -> "STATE Ready|Speaking|Paused"
#   PAUSE/RESUME  -> "PAUSED" / "RESUMED"
#   STOP          -> "STOPPED"      RATE/VOLUME <n> -> "RATE/VOLUME <n>"
#   QUIT          -> "BYE"
# Engine start par ek "READY" banner. PS gotcha: switch ke andar `break`
# while KO nahi todata — isliye $running quit flag hai.
ENGINE_PS = """# JARVISX_TTS_ENGINE v2
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
function Send($m) { [Console]::Out.WriteLine($m); [Console]::Out.Flush() }
Send "READY"
$running = $true
while ($running) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line) { break }
  $i = $line.IndexOf(' ')
  if ($i -lt 0) { $cmd = $line; $arg = "" } else { $cmd = $line.Substring(0,$i); $arg = $line.Substring($i+1) }
  switch ($cmd) {
    "SAY" {
      try {
        $bytes = [Convert]::FromBase64String($arg)
        $text = [Text.Encoding]::UTF8.GetString($bytes)
        [void]$s.SpeakAsync($text)
        Send ("SAYING " + $s.State)
      } catch { Send "ERR bad payload" }
    }
    "STATE" { Send ("STATE " + $s.State) }
    "PAUSE" { $s.Pause(); Send "PAUSED" }
    "RESUME" { $s.Resume(); Send "RESUMED" }
    "STOP" { $s.SpeakAsyncCancelAll(); Send "STOPPED" }
    "RATE" { try { $s.Rate = [int]$arg; Send ("RATE " + $s.Rate) } catch { Send "ERR bad rate" } }
    "VOLUME" { try { $s.Volume = [int]$arg; Send ("VOLUME " + $s.Volume) } catch { Send "ERR bad volume" } }
    "VOICE" {
      if ([string]::IsNullOrWhiteSpace($arg)) { Send "VOICE default" }
      else { try { $s.SelectVoice($arg); Send ("VOICE " + $s.Voice.Name) } catch { Send "ERR bad voice" } }
    }
    "VOICES" {
      $names = @($s.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name })
      Send ("VOICES " + ($names -join "|"))
    }
    "QUIT" { Send "BYE"; $running = $false }
    default { Send "ERR unknown" }
  }
}
$s.Dispose()
"""

VOICE_SETTINGS_PATH = CONFIG_DIR / "voice_settings.json"
_VOICE_SETTINGS_DEFAULTS = {"rate": 0, "volume": 100, "voice": ""}
_SETTINGS_BOUNDS = {"rate": (-10, 10), "volume": (0, 100)}
_ENGINE_SPAWN_COOLDOWN = 60.0     # spawn-fail: itni der dobara mat try
_ENGINE_RESPAWN_BACKOFF = 5.0     # crash: itni der baad respawn
_STATE_POLL_S = 0.2
_READY_GRACE_S = 0.6              # Ready-right-after-SAY race ke liye


def load_voice_settings() -> dict:
    """Saved TTS rate/volume/voice; corrupt/missing file -> honest defaults."""
    settings = dict(_VOICE_SETTINGS_DEFAULTS)
    try:
        if VOICE_SETTINGS_PATH.exists():
            data = json.loads(VOICE_SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for key, default in _VOICE_SETTINGS_DEFAULTS.items():
                    if key not in _SETTINGS_BOUNDS:
                        # voice = SAPI voice name ("" = installed default)
                        settings[key] = str(data.get(key, default) or "").strip()[:80]
                        continue
                    lo, hi = _SETTINGS_BOUNDS[key]
                    try:
                        settings[key] = max(lo, min(hi, int(data.get(key,
                                                                  default))))
                    except (TypeError, ValueError):
                        settings[key] = default
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("voice settings unreadable (%s) - using defaults", exc)
    return settings


def save_voice_settings(settings: dict) -> dict:
    """Clamp + persist (atomic-ish: best effort, honest log on failure)."""
    clean = dict(_VOICE_SETTINGS_DEFAULTS)
    clean["voice"] = str(settings.get("voice", "") or "").strip()[:80]
    for key, default in _VOICE_SETTINGS_DEFAULTS.items():
        if key not in _SETTINGS_BOUNDS:
            continue
        lo, hi = _SETTINGS_BOUNDS[key]
        try:
            clean[key] = max(lo, min(hi, int(settings.get(key, default))))
        except (TypeError, ValueError):
            clean[key] = default
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        VOICE_SETTINGS_PATH.write_text(json.dumps(clean), encoding="utf-8")
    except OSError as exc:
        logger.warning("could not save voice settings (%s)", exc)
    return clean


def bump_voice_setting(key: str, delta: int) -> int | None:
    """Ek setting up/down (tray/voice phrase) — nayi value return."""
    if key not in _SETTINGS_BOUNDS:
        return None
    settings = load_voice_settings()
    settings[key] = settings[key] + delta
    return save_voice_settings(settings)[key]


class _EngineBridge:
    """PowerShell process + reader thread jo stdout lines queue me dalti hai."""

    def __init__(self) -> None:
        self._proc: subprocess.Popen | None = None
        self._lines: queue.Queue = queue.Queue()
        self._tx = threading.Lock()

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self, timeout: float = 6.0) -> None:
        script = CONFIG_DIR / "tts_engine.ps1"
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        # Keep an existing engine intact — EXCEPT a one-time version
        # upgrade: v1 scripts (no marker) lack the VOICE command and get
        # rewritten once to v2; a v2 file (user may have edited it) is
        # never touched again. Rewriting on every startup also needlessly
        # requires write access to %LOCALAPPDATA%.
        try:
            existing = script.read_text(encoding="utf-8") if script.exists() else ""
        except OSError:
            existing = ""
        if "JARVISX_TTS_ENGINE" not in existing:
            script.write_text(ENGINE_PS, encoding="utf-8")
            logger.info("created persistent TTS engine script (v2)")
        else:
            logger.debug("using existing persistent TTS engine script")
        self._proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-File", str(script)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", bufsize=1,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        proc = self._proc

        def _pump() -> None:
            try:
                for line in proc.stdout:
                    self._lines.put(line.rstrip("\r\n"))
            except Exception:  # noqa: BLE001 - process gone
                pass
            self._lines.put("__EOF__")

        threading.Thread(target=_pump, daemon=True).start()
        banner = self._wait("READY", timeout)
        if banner is None:
            self.close()
            raise RuntimeError("TTS engine gave no READY banner")

    def _wait(self, expect: str, timeout: float) -> str | None:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            try:
                line = self._lines.get(timeout=min(remaining, 0.5))
            except queue.Empty:
                if not self.alive:
                    return None
                continue
            if line == "__EOF__":
                return None
            if line.startswith(expect):
                return line
            # stale/unsolicited line — drop it and keep waiting

    def request(self, command: str, expect: str,
                timeout: float = 3.0) -> str | None:
        """Command bhejo + matching response wait karo (tx-serialized)."""
        if not self.alive:
            return None
        with self._tx:
            while True:                     # purana pending response hatao
                try:
                    self._lines.get_nowait()
                except queue.Empty:
                    break
            try:
                self._proc.stdin.write(command + "\n")
                self._proc.stdin.flush()
            except OSError:
                return None
            return self._wait(expect, timeout)

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        try:
            if proc.poll() is None and proc.stdin:
                proc.stdin.close()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
        except OSError:
            pass


class TTSEngine:
    """Persistent SAPI engine — honest failure → caller legacy fallback."""

    def __init__(self) -> None:
        self._bridge = _EngineBridge()
        self._settings = load_voice_settings()
        self._applied = dict(self._settings)
        self._was_ready = False
        self._next_retry = 0.0
        self._next_respawn = 0.0
        self.last_error = ""

    @property
    def healthy(self) -> bool:
        return self._bridge.alive

    def start(self) -> bool:
        if self._bridge.alive:
            return True
        try:
            self._bridge.start()
            self._apply_settings()
            self._was_ready = True
            self.last_error = ""
            logger.info("TTS engine ready (rate=%s volume=%s)",
                        self._settings["rate"], self._settings["volume"])
            return True
        except Exception as exc:  # noqa: BLE001
            self.last_error = str(exc)
            self._was_ready = False
            self._next_retry = time.monotonic() + _ENGINE_SPAWN_COOLDOWN
            logger.warning("TTS engine start failed (%s) - one-shot "
                           "fallback for %ds", exc, int(_ENGINE_SPAWN_COOLDOWN))
            self._bridge.close()
            return False

    def ensure(self) -> bool:
        """Engine usable? (alive, ya cooldown ke baad respawn)."""
        if self._bridge.alive:
            return True
        cooldown = (self._next_respawn if self._was_ready
                    else self._next_retry)
        if time.monotonic() < cooldown:
            return False
        return self.start()

    def _mark_dead(self) -> None:
        self._bridge.close()
        self._next_respawn = time.monotonic() + _ENGINE_RESPAWN_BACKOFF
        logger.warning("TTS engine died - respawning in %ds",
                       int(_ENGINE_RESPAWN_BACKOFF))

    def _apply_settings(self) -> None:
        for key, value in self._settings.items():
            resp = self._bridge.request(f"{key.upper()} {value}",
                                        expect=f"{key.upper()}",
                                        timeout=3.0)
            if resp is None:
                if key == "voice":
                    # Purana engine script (v1) VOICE command nahi rakhta —
                    # voice selection best-effort hai, baqi settings strict.
                    logger.warning("engine script does not support VOICE — "
                                   "voice selection skipped")
                    continue
                raise RuntimeError(f"could not apply {key}")

    def state(self) -> str:
        line = self._bridge.request("STATE", expect="STATE", timeout=3.0)
        if line is None:
            self._mark_dead()
            return ""
        return line.split(" ", 1)[1].strip() if " " in line else ""

    def speak(self, text: str) -> bool:
        """Block jab tak playback na khatam ho; fail par False (fallback)."""
        if not text:
            return True
        if not self.ensure():
            return False
        payload = base64.b64encode(text.encode("utf-8")).decode("ascii")
        response = self._bridge.request(f"SAY {payload}", expect="SAYING",
                                        timeout=5.0)
        if response is None or response.startswith("ERR"):
            self._mark_dead()
            return False
        # STATE-poll till Ready. Grace: SAPI SAY ke turant baad Ready
        # dikha sakta hai (race) — Ready streak (>= GRACE) tabhi maano
        # jab busy state na dekhi ho.
        deadline = time.monotonic() + max(10.0, 8.0 + 0.09 * len(text))
        ready_streak = 0
        saw_busy = False
        while time.monotonic() < deadline:
            state = self.state()
            if state == "":
                return False                    # dead mid-playback
            if state in ("Speaking", "Paused"):
                saw_busy = True
                ready_streak = 0
                if state == "Paused":
                    # user ne tray/hotkey se pause kiya — uska haq
                    deadline = max(deadline, time.monotonic() + 5.0)
            elif state == "Ready":
                if saw_busy:
                    return True
                ready_streak += 1
                if ready_streak * _STATE_POLL_S >= _READY_GRACE_S:
                    return True                 # kabhi busy hi nahi hua
            time.sleep(_STATE_POLL_S)
        # deadline: bolna bahut lamba chala — honestly stop + fallback
        logger.warning("TTS playback deadline hit - stopping engine speech")
        self._bridge.request("STOP", expect="STOPPED", timeout=2.0)
        return False

    def stop(self) -> bool:
        """True sirf tab jab waqai kuch bol raha ho (honest gate)."""
        if not self._bridge.alive:
            return False
        if self.state() not in ("Speaking", "Paused"):
            return False
        return self._bridge.request("STOP", expect="STOPPED",
                                    timeout=2.0) is not None

    def pause(self) -> bool:
        if not self._bridge.alive or self.state() != "Speaking":
            return False
        return self._bridge.request("PAUSE", expect="PAUSED",
                                    timeout=2.0) is not None

    def resume(self) -> bool:
        if not self._bridge.alive or self.state() != "Paused":
            return False
        return self._bridge.request("RESUME", expect="RESUMED",
                                    timeout=2.0) is not None

    def apply_setting(self, key: str, value: int) -> bool:
        if key not in _SETTINGS_BOUNDS:
            return False
        lo, hi = _SETTINGS_BOUNDS[key]
        value = max(lo, min(hi, int(value)))
        self._applied[key] = value
        if self._bridge.alive:
            line = self._bridge.request(f"{key.upper()} {value}",
                                        expect=f"{key.upper()}",
                                        timeout=3.0)
            if line is None:
                self._mark_dead()
                return False
        return True

    def close(self) -> None:
        if self._bridge.alive:
            try:
                self._bridge.request("QUIT", expect="BYE", timeout=2.0)
            except Exception:  # noqa: BLE001 - best effort shutdown
                pass
        self._bridge.close()


_ENGINE: TTSEngine | None = None
_ENGINE_LOCK = threading.Lock()


def init_engine() -> TTSEngine | None:
    """Shared engine start/reuse; None = cooldown me hai (caller fallback)."""
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is None:
            _ENGINE = TTSEngine()
        if not _ENGINE.ensure():
            return None
        return _ENGINE


def close_engine() -> None:
    global _ENGINE
    with _ENGINE_LOCK:
        if _ENGINE is not None:
            _ENGINE.close()
            _ENGINE = None


def _tts_bump(key: str, delta: int) -> int | None:
    """Setting persist + live apply (tray menu / voice phrase)."""
    value = bump_voice_setting(key, delta)
    if value is None:
        return None
    engine = _ENGINE
    if engine is not None:
        engine.apply_setting(key, value)
    return value


def _tts_engine_call(method: str) -> bool:
    """Tray se pause/resume — engine off ho toh honest False."""
    engine = _ENGINE
    if engine is None:
        return False
    return bool(getattr(engine, method)())


def _speakable(text: str) -> str:
    """Strip markdown so the voice does not read out 'asterisk asterisk'."""
    text = re.sub(r"[#*_`>~|]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:1500]


def speak(text: str, voice: str | None = None) -> None:
    """Speak with a Windows voice. Offline. Never raises.

    Pehle persistent engine (0 extra process per reply), warna honest
    one-shot legacy fallback — valid reply KABHI chup nahi hota.
    """
    text = _speakable(text or "")
    if not text:
        return
    if not IS_WINDOWS:
        print(text)
        return
    if voice is None:                     # custom voice = legacy path
        engine = init_engine()
        if engine is not None and engine.speak(text):
            return
    _legacy_speak(text, voice)


def _legacy_speak(text: str, voice: str | None = None) -> None:
    """One-shot PowerShell SAPI — engine spawn-fail/crash ka fallback."""
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        say_file = CONFIG_DIR / "_say.txt"
        say_file.write_text(text, encoding="utf-8")
        select = f"$s.SelectVoice('{voice}');" if voice else ""
        ps = (
            "Add-Type -AssemblyName System.Speech;"
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
            f"{select}"
            f"$s.Speak([System.IO.File]::ReadAllText('{say_file}',"
            " [System.Text.Encoding]::UTF8))"
        )
        process = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        with _SPEECH_LOCK:
            global _SPEECH_PROCESS
            _SPEECH_PROCESS = process
        try:
            process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            logger.warning("speech playback timed out; stopping it")
            if process.poll() is None:
                process.terminate()
    except Exception as exc:  # noqa: BLE001 - a mute speaker must not kill the loop
        logger.warning("could not speak (%s)", exc)
        print(text)
    finally:
        if "process" in locals():
            with _SPEECH_LOCK:
                if _SPEECH_PROCESS is process:
                    _SPEECH_PROCESS = None


def chime() -> None:
    """Two short beeps so you know Jarvis heard the wake word."""
    if not IS_WINDOWS:
        return
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "[Console]::Beep(880,120);[Console]::Beep(1320,180)"],
            timeout=10, capture_output=True,
        )
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------- speech in
# Google's free recognizer is English-first; a Roman-Urdu speaker's spoken
# Urdu/Hindi often comes back empty on en-US. Try a small cascade and take
# the first transcription that understands the audio.
STT_LANG_CASCADE = ("en-US", "en-PK", "ur-PK", "hi-IN")

# Offline STT fallback (Phase 2): vosk en-IN model — Google cascade fail/
# khali hone par. Model ek baar load hota hai (session cache).
VOSK_MODEL_NAME = "vosk-model-small-en-in-0.4"
_VOSK_MODEL = None


def _looks_like_speech(text: str) -> bool:
    """Reject noise hallucinations (e.g. 'UcUOO3UO U?U^' from ur-PK).

    Google happily returns garbled junk for near-silence; sending that to
    the agent wastes a round trip and confuses the user. Real speech is
    overwhelmingly letters and spaces.
    """
    if len(text) < 4:
        return False
    letters = sum(c.isalpha() or c.isspace() for c in text)
    return letters / len(text) >= 0.75


def _locale_for(lang: str) -> str | None:
    """Backend locale that matches the language we transcribed with."""
    return "ur" if lang.lower().startswith("ur") else None


def _autogain(pcm: bytes) -> bytes:
    """Amplify quiet mic audio before STT (never above int16).

    Measured on this machine: a speaking voice peaks at ~1500 (RMS
    ~100) — Google's recognizer often returns nothing for audio that
    quiet. Target peak ~8000 (still -12 dBFS headroom, no clipping of
    the original signal's shape); quiet noise is boosted too but stays
    far below speech after the gain cap.
    """
    import numpy as np

    a = np.frombuffer(pcm, dtype=np.int16)
    if a.size == 0:
        return pcm
    peak = int(np.max(np.abs(a)))
    if peak == 0 or peak >= 4000:          # loud enough already
        return pcm
    gain = min(8000.0 / peak, 8.0)
    out = np.clip(a.astype(np.float32) * gain,
                  -32768, 32767).astype(np.int16)
    return out.tobytes()


def _transcribe_offline(pcm: bytes, rate: int, language: str) -> str:
    """Offline STT fallback (vosk, en-IN model) — model missing -> "".

    Google cascade khali/network-fail hone par chalti hai; sirf en*
    languages (model en-IN hai — Urdu/hi ke liye offline model nahi,
    honest ""). Pehli baar model load ~1-2s (session me ek baar).
    """
    global _VOSK_MODEL
    if not str(language).lower().startswith("en"):
        return ""
    model_dir = CONFIG_DIR / "models" / VOSK_MODEL_NAME
    if not model_dir.is_dir():
        return ""
    try:
        import json as _json

        import vosk
        vosk.SetLogLevel(-1)
        if _VOSK_MODEL is None:
            _VOSK_MODEL = vosk.Model(str(model_dir))
        rec = vosk.KaldiRecognizer(_VOSK_MODEL, int(rate))
        rec.AcceptWaveform(bytes(pcm))
        text = (_json.loads(rec.FinalResult()).get("text") or "").strip()
        if text:
            logger.info("offline vosk fallback transcribed: %r", text)
        return text
    except Exception as exc:  # noqa: BLE001 — fallback must never break STT
        logger.info("offline STT unavailable: %s", exc)
        return ""


def transcribe(pcm: bytes, rate: int, language: str) -> tuple[str, str]:
    """Transcribe with language fallback. Returns (text, language_used).

    Empty text = the audio was heard but not understood in any language.
    Raises RuntimeError only when EVERY attempt hit a network/service error.
    """
    import speech_recognition as sr

    if not pcm or len(pcm) < rate:      # less than a second of audio
        _latency_set("stt", 0.0)
        return "", language
    t_stt = time.perf_counter()
    pcm = _autogain(pcm)                # quiet mic -> boost for Google
    rec = sr.Recognizer()
    rec.operation_timeout = 20           # never hang forever on the network
    audio = sr.AudioData(pcm, rate, 2)
    tried: list[str] = []
    errors: list[str] = []
    for lang in dict.fromkeys([language, *STT_LANG_CASCADE]):
        tried.append(lang)
        try:
            text = (rec.recognize_google(audio, language=lang) or "").strip()
            if text and _looks_like_speech(text):
                if lang != language:
                    logger.info("transcribed via fallback lang %s", lang)
                _latency_set("stt", _latency_ms_since(t_stt))
                return text, lang
            if text:
                logger.info("discarded noise hallucination from %s: %r", lang, text)
        except sr.UnknownValueError:
            continue                     # this language did not get it
        except sr.RequestError as exc:
            errors.append(f"{lang}: {exc}")
    # Google ne nahi samjha (ya network down) — offline vosk fallback.
    offline = _transcribe_offline(pcm, rate, language)
    _latency_set("stt", _latency_ms_since(t_stt))
    if offline:
        return offline, language
    if errors and len(errors) == len(tried):
        raise RuntimeError(
            "speech service unavailable (" + "; ".join(errors) + ")")
    return "", language


# -------------------------------------------------------------- the server
def _save_wake_audio(pcm: bytes, rate: int, tag: str) -> None:
    """Har wake ki audio WAV me dump — 'nothing understood' cases ko
    baad me sun kar diagnose kiya ja sake (noise false-wake ya mic issue).
    Sirf last 10 files rakhi jati hain.
    """
    try:
        d = CONFIG_DIR / "wake_audio"
        d.mkdir(parents=True, exist_ok=True)
        import wave as _wave
        path = d / f"wake_{time.strftime('%Y%m%d_%H%M%S')}_{tag}.wav"
        with _wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        old = sorted(d.glob("wake_*.wav"))
        for f in old[:-10]:
            try:
                f.unlink()
            except OSError:
                pass
        logger.info("wake audio saved: %s (%.1fs)", path.name, len(pcm) / (2 * rate))
    except Exception as exc:  # noqa: BLE001 — debug dump must never break the loop
        logger.warning("could not save wake audio: %s", exc)


def _save_debug_clip(pcm: bytes, rate: int, tag: str) -> None:
    """Soft-wake FAIL ki audio -> %LOCALAPPDATA%/JarvisX/debug_clips/.

    Clip sun kar decide karein: accent ka masla (STT khali), background
    speech, ya mic hi quiet hai. Sirf last 20 files rakhi jati hain.
    """
    try:
        d = CONFIG_DIR / "debug_clips"
        d.mkdir(parents=True, exist_ok=True)
        import wave as _wave
        safe = re.sub(r"[^0-9A-Za-z_.-]", "_", tag)
        path = d / f"soft_{time.strftime('%Y%m%d_%H%M%S')}_{safe}.wav"
        with _wave.open(str(path), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm)
        old = sorted(d.glob("soft_*.wav"))
        for f in old[:-20]:
            try:
                f.unlink()
            except OSError:
                pass
        logger.info("debug clip saved: %s (%.1fs)",
                    path.name, len(pcm) / (2 * rate))
    except Exception as exc:  # noqa: BLE001 - debug dump must never break listening
        logger.warning("could not save debug clip: %s", exc)


# ------------------------------------------------- local fast path (0 sec)
# Commands the desktop listener can answer or execute ITSELF: app kholna,
# URL kholna, chitchat. Backend LLM ko is CPU par 25-70s lagte hain — yeh
# layer unhe 0 second me karti hai, isliye "WhatsApp on karo" jaisi cheezein
# foran chalti hain. Koi match nahi hua -> server (business commands).

# (patterns, url, spoken label)
_URL_APPS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("youtube", "\u06cc\u0648\u0679\u06cc\u0648\u0628"), "https://www.youtube.com", "YouTube"),
    (("gmail", "email", "e-mail", "\u0627\u06cc \u0645\u06cc\u0644", "\u062c\u0645 \u0645\u06cc\u0644"),
     "https://mail.google.com", "Gmail"),
    (("facebook", "\u0641\u06cc\u0633 \u0628\u06a9"), "https://www.facebook.com", "Facebook"),
    (("instagram", "\u0627\u0646\u0633\u0679\u0627\u06af\u0631\u0627\u0645"),
     "https://www.instagram.com", "Instagram"),
    (("chrome", "browser", "internet", "\u0628\u0631\u0627\u0648\u0632\u0631"),
     "https://www.google.com", "browser"),
    (("google", "\u06af\u0648\u06af\u0644"), "https://www.google.com", "Google"),
)

# Message-compose karne ki guzarish ho toh app tab bhi khol dein par server
# hi aage baat kare — local layer "message bhejo" ko apne paas nahi rakhti.
_GUARD_WORDS = ("message", "msg", "bhejo", "bhej", "send", "likho", "likh",
                "call", "sms", "text karo")
_BUSINESS_WORDS = ("task", "lead", "client", "invoice", "bill", "summary",
                   "report", "revenue", "employee", "approval", "email",
                   "kaam", "hisaab", "pana", "paisa")


def _say_lang(used_lang: str, en: str, roman: str) -> str:
    """Reply usi zubaan me jo user ne boli.

    ur/hi boli gayi toh Roman Urdu (Windows SAPI Urdu script nahi padh
    sakta — backend bhi Roman Urdu hi bolta hai), warna English.
    """
    return roman if used_lang.startswith(("ur", "hi")) else en


def _open_url(url: str) -> bool:
    try:
        os.startfile(url)          # default browser
        return True
    except OSError:
        return False


# --- YouTube: search URL ya seedha pehla video (STEP 1) ---------------
_YT_WORDS = ("youtube", "\u06cc\u0648\u0679\u06cc\u0648\u0628")   # youtube / یوٹیوب
# Platform + filler words hata kar baqi = asli search query.
_YT_STRIP = ("play", "please", "open", "search", "find", "on", "pe", "par",
             "youtube", "yt", "kholo", "kholein", "chalao", "chala do",
             "chala", "lagao", "bajao", "sunao", "dikhao", "chalu", "do")


def _youtube_query(t: str) -> str:
    """'youtube pe sad song chalao' -> 'sad song' ('' = sirf homepage)."""
    q = t
    for w in sorted(_YT_STRIP, key=len, reverse=True):
        if w.isascii():
            q = re.sub(rf"\b{re.escape(w)}\b", " ", q, flags=re.IGNORECASE)
        else:
            q = q.replace(w, " ")
    return re.sub(r"\s+", " ", q).strip(" .,!?:-\"'")


def _yt_available() -> bool:
    try:
        import yt_dlp  # noqa: F401 — backend venv me installed
        return True
    except Exception:  # noqa: BLE001
        return False


def _yt_first_video_id(query: str) -> str:
    """Pehla search result ka video id (yt-dlp, 35s timeout) — warna ''.

    Is connection par yt-dlp ~28s leta hai — isliye caller PEHLE search
    URL khol deta hai (0s), phir thread me ye resolve hoti hai.
    """
    try:
        flags = subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0
        r = subprocess.run(
            [sys.executable, "-m", "yt_dlp", "--no-warnings", "--skip-download",
             "--playlist-items", "1", "--print", "id", f"ytsearch1:{query}"],
            capture_output=True, text=True, timeout=35, creationflags=flags)
        for line in (r.stdout or "").splitlines():
            line = line.strip()
            if re.fullmatch(r"[\w-]{11}", line):
                return line
    except Exception as exc:  # noqa: BLE001 — network/timeout = search hi rahega
        logger.info("yt-dlp lookup failed (%s) — search URL hi active", exc)
    return ""


def _open_youtube(query: str, used_lang: str) -> str:
    """YouTube kholo: search URL TURANT (0s), aur yt-dlp ho to background
    thread me pehla video resolve karke seedha watch-tab bhi khol do taake
    gaana khud chal jaye. Jawab bolna kaam shuru hone se pehle hota hai.
    """
    from urllib.parse import quote_plus

    if not query:
        if not _open_url("https://www.youtube.com"):
            return None
        return _say_lang(used_lang, "Opening YouTube.",
                         "YouTube khol raha hoon.")
    search = "https://www.youtube.com/results?search_query=" + quote_plus(query)
    if not _open_url(search):                 # turant: results dikhte hain
        return None                           # caller server par jane dega
    if _yt_available():
        def worker() -> None:                 # baad me: seedha playback
            try:
                vid = _yt_first_video_id(query)
                if vid and _open_url(f"https://www.youtube.com/watch?v={vid}"):
                    logger.info("yt-dlp: direct video opened for %r (%s)",
                                query, vid)
                elif not vid:
                    logger.info("yt-dlp: no video id for %r — search tab hi "
                                "active", query)
            except Exception as exc:  # noqa: BLE001 — thread death log honi chahiye
                logger.info("yt-dlp: background resolve failed (%s) — search "
                            "tab hi active", exc)

        global _YT_THREAD
        _YT_THREAD = threading.Thread(target=worker, daemon=True)
        _YT_THREAD.start()
    return _say_lang(used_lang, f"Opening '{query}' on YouTube.",
                     f"YouTube par '{query}' khol raha hoon.")


# --- media playback control (Phase 3: YouTube playback commands) --------
# VK_MEDIA_* keys system-level jaate hain (browser ka active tab YouTube
# ho to player control hota hai). Verification HONEST chain:
#   1) Windows media session (winrt) — exact title + Playing/Paused
#   2) YouTube window title (EnumWindows) + browser audio active-state
#      (pycaw) — heuristic
#   3) sirf "key bheja" — state verify na ho sake toh saaf bolte hain.
_VK_MEDIA = {"next": 0xB0, "prev": 0xB1, "stop": 0xB2, "play_pause": 0xB3,
             "mute": 0xAD, "vol_down": 0xAE, "vol_up": 0xAF}
_YT_CTX = ("video", "youtube", "یوٹیوب", "ویڈیو", "gaana", "گانا", "song",
           "music", "playback", "clip", "reels", "audio")


def _media_key(action: str) -> bool:
    """Playback control: pehle Windows media session (exact, app ko
    seedha command), fallback = VK_MEDIA_* keys. True = command accept
    hui (verify state alag se _playback_state se hoti hai)."""
    # --- 1) winrt session control (Phase 3: exact + verified) --------
    if action in ("play_pause", "stop", "next", "prev", "resume"):
        try:
            import asyncio

            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as _Mgr)

            async def _act() -> bool:  # noqa: ANN202
                mgr = await _Mgr.request_async()
                session = mgr.get_current_session()
                if session is None:
                    return False
                if action == "play_pause":
                    st = int(session.get_playback_info().playback_status)
                    # 4 = Playing (Closed0/Open1/Changing2/Stopped3/
                    # Playing4/Paused5) — playing ho toh pause, warna play
                    ok = await (session.try_pause_async() if st == 4
                                else session.try_play_async())
                elif action in ("resume",):
                    ok = await session.try_play_async()
                elif action == "stop":
                    ok = await session.try_stop_async()
                elif action == "next":
                    ok = await session.try_skip_next_async()
                else:
                    ok = await session.try_skip_previous_async()
                return bool(ok)

            _loop = asyncio.new_event_loop()
            try:
                done = _loop.run_until_complete(_act())
            finally:
                _loop.close()
            if done:
                logger.info("winrt media control accepted: %s", action)
                return True
            # session nahi ya command reject — keys pe jao
        except Exception as exc:  # noqa: BLE001 — fallback chalti rahe
            logger.debug("winrt control unavailable (%s) — media keys", exc)
    # --- 2) media keys (system-level; vol/mute yahin se) -------------
    vk = _VK_MEDIA.get(action if action != "resume" else "play_pause")
    if vk is None:
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        user32.keybd_event(vk, 0, 0, 0)          # down
        user32.keybd_event(vk, 0, 2, 0)          # up (KEYEVENTF_KEYUP)
        logger.info("media key sent: %s (vk 0x%02X)", action, vk)
        return True
    except Exception as exc:  # noqa: BLE001 — key must never break the loop
        logger.info("media key %s failed: %s", action, exc)
        return False


def _window_titles_contains(needle: str) -> list[str]:
    """Visible window titles jo needle (lowercase match) contain karein."""
    import ctypes
    import ctypes.wintypes as wt

    found: list[str] = []
    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

    def _cb(hwnd, _lparam):  # noqa: ANN001 — ctypes signature
        try:
            if not ctypes.windll.user32.IsWindowVisible(hwnd):
                return True
            buf = ctypes.create_unicode_buffer(512)
            ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
            if needle in buf.value.lower():
                found.append(buf.value)
        except Exception:  # noqa: BLE001 — ek window fail = skip
            pass
        return True

    try:
        ctypes.windll.user32.EnumWindows(enum_proc(_cb), 0)
    except Exception as exc:  # noqa: BLE001
        logger.debug("EnumWindows failed: %s", exc)
    return found


def _playback_state() -> str:
    """Best-effort playback verification — jo verify ho sake sach wahi."""
    # 1) Windows media session (exact) — python-winrt, agar installed ho.
    try:
        import asyncio

        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager as _Mgr)

        async def _grab():  # noqa: ANN202
            mgr = await _Mgr.request_async()
            session = mgr.get_current_session()
            if session is None:
                return None
            # python-winrt: async property getters (get_ nahi chalta)
            props = await session.try_get_media_properties_async()
            status = session.get_playback_info().playback_status
            app = session.source_app_user_model_id
            return f"{props.title} [{status}] app={app}"

        _loop = asyncio.new_event_loop()
        try:
            info = _loop.run_until_complete(_grab())
        finally:
            _loop.close()
        if info:
            return f"media-session {info}"
    except Exception as exc:  # noqa: BLE001 — fallback chain chalti rahe
        logger.debug("winrt media session unavailable: %s", exc)
    # 2) YouTube window + browser audio state (heuristic, honest label).
    wins = _window_titles_contains("youtube")
    try:
        from pycaw.pycaw import AudioUtilities
        active = False
        for sess in AudioUtilities.GetAllSessions():
            proc = sess.Process
            name = ((proc.name() if proc else "") or "").lower()
            if name in ("chrome.exe", "msedge.exe", "firefox.exe",
                        "brave.exe", "opera.exe"):
                state = sess.State
                # pycaw int deta hai: 0=Inactive 1=Active 2=Expired;
                # kuch versions enum-like. Dono handle karo.
                if isinstance(state, int):
                    if state == 1:
                        active = True
                        break
                else:
                    sname = str(getattr(state, "name", state))
                    if sname.endswith("Active") and "Inactive" not in sname:
                        active = True
                        break
        if wins:
            return (f"window {wins[0][:50]!r}, browser audio "
                    f"{'ACTIVE (playing?)' if active else 'silent (paused?)'}"
                    " — heuristic, player state exact nahi")
    except Exception as exc:  # noqa: BLE001
        logger.debug("pycaw probe failed: %s", exc)
        if wins:
            return f"window {wins[0][:50]!r} — state verify nahi ho paya"
    if wins:
        return f"window {wins[0][:50]!r} — state verify nahi ho paya"
    return "koi YouTube window nahi mili"


def _yt_control(t: str) -> str | None:
    """Command media-control hai (YouTube/video context ke saath)? -> action."""
    if not any(c in t for c in _YT_CTX):
        return None
    if any(p in t for p in ("next", "agla ", "agli ", "skip")):
        return "next"
    if any(p in t for p in ("previous", "prev", "pichla", "pichli",
                            "last video", "waps")):
        return "prev"
    if any(p in t for p in ("mute", "sound off", "awaaz band", "silent")):
        return "mute"
    if any(p in t for p in ("volume up", "awaaz barha", "louder")):
        return "vol_up"
    if any(p in t for p in ("volume down", "awaaz kam", "quieter")):
        return "vol_down"
    if any(p in t for p in ("stop", "band karo", "band kardo")):
        return "stop"
    if any(p in t for p in ("pause", "resume", "chalu karo", "continue")):
        return "play_pause"
    return None


_MEDIA_LABELS = {
    "play_pause": ("Play/pause toggled", "Play/pause kiya"),
    "stop": ("Playback stopped", "Playback rok diya"),
    "next": ("Next track", "Agla gaana"),
    "prev": ("Previous track", "Pichla gaana"),
    "vol_up": ("Volume up", "Awaaz barha di"),
    "vol_down": ("Volume down", "Awaaz kam ki"),
    "mute": ("Muted", "Mute kiya"),
}


def _media_reply(action: str, used_lang: str) -> str:
    """Key bhejo + jo verify ho sake state bolo (honest, kabhi jhoot nahi)."""
    en, roman = _MEDIA_LABELS.get(action, (action, action))
    base = _say_lang(used_lang, en + ".", roman + ".")
    if not _media_key(action):
        return _say_lang(used_lang, "Could not send the media key.",
                         "Media key nahi bhej saka.")
    return f"{base} ({_playback_state()})"


def _open_whatsapp() -> bool:
    """WhatsApp desktop app (user ka logged-in session), warna Web
    fallback."""
    try:
        os.startfile("whatsapp:")  # protocol registered by the installer
        return True
    except OSError:
        pass
    # Microsoft Store WhatsApp (AppsFolder launch) — exe path nahi hota
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-StartApps | Where-Object Name -like 'WhatsApp*').AppID"],
            capture_output=True, text=True, timeout=15)
        lines = [x.strip() for x in (out.stdout or "").splitlines()
                 if x.strip()]
        if lines:
            subprocess.Popen(["explorer.exe",
                              f"shell:AppsFolder\\{lines[0]}"])
            return True
    except Exception:  # noqa: BLE001
        pass
    for exe in (
        Path(os.environ.get("LOCALAPPDATA", "")) / "WhatsApp" / "WhatsApp.exe",
        Path(os.environ.get("ProgramFiles", "")) / "WhatsApp" / "WhatsApp.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "WhatsApp" / "WhatsAppStandalone64.exe",
    ):
        if exe.is_file():
            try:
                subprocess.Popen([str(exe)])
                return True
            except OSError:
                continue
    return _open_url("https://web.whatsapp.com")   # last resort


def local_command(text: str, used_lang: str) -> str | None:
    """Turant jawab/kaam agar command local hai — warna None (server ko)."""
    t = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not t:
        return None
    guarded = any(w in t for w in _GUARD_WORDS)

    # --- media playback control (Phase 3: YouTube pause/resume/...) ----
    # Context word (video/youtube/song...) ZAROORI hai — warna generic
    # "volume up"/"stop" TTS wale hi rehte. YouTube open se PEHLE check
    # ("youtube pause" = control, naya tab kholna nahi).
    media_action = _yt_control(t)
    if media_action is not None:
        return _media_reply(media_action, used_lang)

    # --- WhatsApp send flow (Phase 3) — guard words se PEHLE ----------
    # "bhejo/send" ab server par nahi jaata: contact lookup -> readback
    # -> approval (default DENY) -> official deep link -> verify.
    # "whatsapp kholo" (sirf open) yahan nahi aata — handle() None
    # return karta hai aur apps section khulta hai.
    # NOTE: length guard (90) iske BAAD hai — dictation lambi ho sakti
    # hai ("owner ko message karo ...") aur flow tab bhi chalna chahiye.
    wa_reply = wa_flow.handle(t, used_lang)
    if wa_reply is not None:
        return wa_reply
    if len(t) > 90:
        return None

    # --- apps / URLs (0 second) ------------------------------------
    if not guarded:
        if any(p in t for p in ("whatsapp", "\u0648\u0627\u0679\u0633")):
            if _open_whatsapp():
                return _say_lang(used_lang, "WhatsApp is opening now.",
                                 "WhatsApp khol diya hai.")
        if any(p in t for p in ("notepad", "\u0646\u0648\u067c \u067e\u06cc\u0681")):
            try:
                subprocess.Popen(["notepad.exe"])
                return _say_lang(used_lang, "Notepad is opening.",
                                 "Notepad khol raha hoon.")
            except OSError:
                pass
        if (any(p in t for p in ("calculator", "\u06a9\u06cc\u0644\u06a9\u0648\u0644\u06cc\u067c\u0631"))
                or re.search(r"\bcalc\b", t)):
            try:
                subprocess.Popen(["calc.exe"])
                return _say_lang(used_lang, "Calculator is opening.",
                                 "Calculator khol raha hoon.")
            except OSError:
                pass
        # YouTube: query ho to search / pehla video (STEP 1 fix — pehle
        # sirf homepage khulta tha, "play X on youtube" bhi).
        if any(p in t for p in _YT_WORDS) or re.search(r"\byt\b", t):
            reply = _open_youtube(_youtube_query(t), used_lang)
            if reply is not None:
                return reply
        for words, url, label in _URL_APPS:
            if any(p in t for p in words):
                if _open_url(url):
                    return _say_lang(used_lang, f"Opening {label}.",
                                     f"{label} khol raha hoon.")

    # --- voice controls (local, 0 second) --------------------------
    # Stop HAMESHA local; speed/volume sirf tab jab command business na
    # ho (warna sawal server ko jana chahiye).
    if any(p in t for p in ("stop speaking", "stop talking", "ruk jao",
                            "chup karo", "chup ho jao", "stop audio",
                            "\u0686\u067e \u06a9\u0631\u0648",
                            "\u0631\u0648\u06a9 \u062c\u0627\u0624")):
        stop_speaking()
        return _say_lang(used_lang, "Stopped.", "Ruk gaya.")
    business = any(w in t for w in _BUSINESS_WORDS)
    if not business:
        if any(p in t for p in ("speak faster", "tez bolo", "faster please",
                                "\u062a\u06cc\u0632 \u0628\u0648\u0644\u0648")):
            value = _tts_bump("rate", +1)
            if value is not None:
                return _say_lang(used_lang, f"Okay - speed is {value}.",
                                 f"Theek hai - speed ab {value} hai.")
        if any(p in t for p in ("speak slower", "ahista bolo", "slow down",
                                "\u0622\u0647\u0633\u062a\u0647 \u0628\u0648\u0644\u0648")):
            value = _tts_bump("rate", -1)
            if value is not None:
                return _say_lang(used_lang, f"Okay - speed is {value}.",
                                 f"Theek hai - speed ab {value} hai.")
        if any(p in t for p in ("volume up", "awaaz barhao", "louder",
                                "\u0622\u0648\u0627\u0632 \u0628\u0691\u0647\u0627\u0624")):
            value = _tts_bump("volume", +10)
            if value is not None:
                return _say_lang(used_lang, f"Okay - volume is {value}.",
                                 f"Theek hai - volume ab {value} hai.")
        if any(p in t for p in ("volume down", "awaaz kam karo", "quieter",
                                "\u0622\u0648\u0627\u0632 \u06a9\u0645 \u06a9\u0631\u0648")):
            value = _tts_bump("volume", -10)
            if value is not None:
                return _say_lang(used_lang, f"Okay - volume is {value}.",
                                 f"Theek hai - volume ab {value} hai.")

    # --- chitchat (sirf tab jab command chhoti ho) ------------------
    short = len(t) <= 45
    if short and not business:
        if re.search(r"\b(hi|hey|hello|salam|assalam)\b", t) or any(
                p in t for p in ("kya haal", "kaise ho", "how are you",
                                 "\u0627\u0644\u0633\u0644\u0627\u0645", "\u0633\u0644\u0627\u0645",
                                 "\u06c1\u06cc\u0644\u0648")):
            return _say_lang(used_lang,
                             "Hello! I am listening — go ahead.",
                             "Ji, main sun raha hoon — batayein.")
        if any(p in t for p in ("thank", "shukriya", "\u0634\u06a9\u0631\u06cc\u062e")):
            return _say_lang(used_lang, "You're welcome.", "Ji, welcome.")
        if any(p in t for p in ("are you listening", "sun rahe ho",
                                "sun raha ho", "can you hear me")):
            return _say_lang(used_lang, "Yes — loud and clear.",
                             "Ji, bilkul sun raha hoon.")
        if any(p in t for p in ("who are you", "what are you",
                                "tum kaun ho", "aap kaun hain")):
            return _say_lang(
                used_lang,
                "I am JARVIS, your desktop assistant.",
                "Main JARVIS hoon, aapka desktop assistant.")
        if any(p in t for p in ("what can you do", "what do you do",
                                "kya kar sakte ho", "kya kar sakte hain")):
            return _say_lang(
                used_lang,
                "I open your apps and websites, check tasks and leads, "
                "and answer questions.",
                "Main aapke apps aur websites kholta hoon, tasks aur "
                "leads batata hoon, aur sawalat ka jawab deta hoon.")
        if any(p in t for p in ("goodbye", "bye bye", "khuda hafiz",
                                "allah hafiz")):
            return _say_lang(
                used_lang,
                "Goodbye — I am here when you need me.",
                "Khuda hafiz — jab zaroorat ho, main yahin hoon.")
        if any(p in t for p in ("time kya hua", "what's the time",
                                "what is the time", "kitne baje",
                                "waqt kya", "\u0648\u0642\u062a \u06a9\u06cc\u0627")):
            now = datetime.now().strftime("%I:%M %p").lstrip("0")
            return _say_lang(used_lang, f"It is {now} now.",
                             f"Abhi time {now} hai.")
    return None


_RETRY_DELAY_S = 1.5  # transient network error ke beech ka gap (resume fix)


def run_command_on_server(server: str, token: str, text: str,
                          locale: str | None = None, timeout: int = 180) -> str:
    """POST the transcript and return words to speak back.

    Timeout is generous (180s): while a video renders, ffmpeg/Pillow
    saturate the CPU and Ollama queues the agent's LLM calls behind the
    video script â€” a reply can legitimately take 2+ minutes. Timing out
    there made Jarvis say "I could not reach the server" exactly when the
    user was talking to him.
    """
    url = server.rstrip("/") + "/api/v1/agents/voice-command"
    payload: dict = {"text": text}
    if locale:
        payload["locale"] = locale
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "X-Agent-Token": token},
        method="POST",
    )
    # Sleep-resume ke baad Windows ka pehla connection aksar WinError 64
    # ("specified network name is no longer available") deta hai — ek
    # chhota retry network stack ko reset hone deta hai. Timeout retry
    # nahi karta (server slow hai; dobara wait sirf aur intezar badhayega).
    attempts = 2
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode() or "{}")
            break
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                return ("I am not paired with the JARVIS X server any more. "
                        "Run pairing again.")
            logger.error("server rejected the command: HTTP %s", exc.code)
            return f"The server refused that command, HTTP {exc.code}."
        except TimeoutError:
            logger.error("server timed out after %ss", timeout)
            return "The JARVIS X server took too long to answer."
        except Exception as exc:  # noqa: BLE001
            if attempt < attempts:
                logger.warning(
                    "server unreachable (attempt %d/%d): %s — retrying in %.1fs",
                    attempt, attempts, exc, _RETRY_DELAY_S)
                time.sleep(_RETRY_DELAY_S)
                continue
            logger.error("server unreachable: %s", exc)
            return "I could not reach the JARVIS X server."
    else:
        return "I could not reach the JARVIS X server."

    reply = (data.get("reply") or "").strip()
    if data.get("emergency_stop"):
        return reply or "Emergency stop is active, so I am not running anything."
    # Agar Jarvis ne koi action kiya jise manzoori chahiye (client/lead/
    # task banaya waghera) toh user ko batayein — "bata ke karna".
    approvals = data.get("approvals") or []
    if approvals and "approval" not in reply.lower():
        note = (" Approval request bhej di gayi hai — Approvals Center "
                "mein manzoori ka intezaar hai."
                if (locale or "").startswith(("ur", "hi")) else
                " I have sent an approval request — it is waiting in the "
                "Approvals Center.")
        reply = (reply + note).strip()
    if not reply:
        return "I have no answer for that."
    return reply


def _flush_replies(stream) -> None:
    """Queued background replies bol do + apna echo mic se drain karo.

    wait_for_wake aur run_voice_loop dono isse call karte hain — isliye
    background dispatch ka jawab minutes tak nahi atka (wake scan ke
    beech me bhi turant bolta hai). Mic isi thread par hai, toh drain
    safe hai.
    """
    while _REPLY_Q:
        orig, reply, anchor, srv = _REPLY_Q.popleft()
        _latency_set("server", srv)
        if anchor is not None:
            _latency_set("e2e", _latency_ms_since(anchor))
        _log_latency()
        logger.info("reply: %s", reply)
        record_command_history(orig, reply)
        speak(reply)
        # Echo guard: SAPI async hai — text-length estimate tak mic
        # deaf rakho, warna lambi reply ke baach ki echo wake ko dobara
        # trigger karti thi (observed: wake 1-3s after every reply).
        _drain(stream, min(25.0, max(3.0, 0.06 * len(reply) + 1.0)))


def _dispatch_bg(server: str, token: str, text: str, used_lang: str) -> None:
    """Background server dispatch — reply queue me, loop kabhi block nahi."""
    t_srv = time.perf_counter()
    try:
        reply = run_command_on_server(server, token, text,
                                      locale=_locale_for(used_lang))
    except Exception as exc:  # noqa: BLE001 — queue me honest failure
        logger.error("background dispatch failed: %s", exc)
        reply = "I could not complete that command."
    _REPLY_Q.append((text, reply, _T0, _latency_ms_since(t_srv)))


def acquire_lock(name: str) -> bool:
    """Single-instance guard: two listeners would fight over the microphone.

    Uses an OS-level lock (see ``locks.py``) â€” a PID file alone is unsafe
    because Windows can re-issue a dead PID to an unrelated process.
    """
    global _LOCK_HANDLE
    ok, fh = locks.acquire(name, CONFIG_DIR)
    _LOCK_HANDLE = fh
    return ok


def release_lock(name: str) -> None:
    global _LOCK_HANDLE
    locks.release(_LOCK_HANDLE)
    _LOCK_HANDLE = None


# ------------------------------------------------------------------- loop
def run_voice_loop(server: str, token: str, language: str = "en-US",
                   threshold: float = 0.15, patience: int = 1,
                   max_seconds: float = 8.0, once: bool = False,
                   use_tts: bool = True, with_tray: bool = True,
                   with_hotkeys: bool = True,
                   ptt_hotkey: str | None = None,
                   gain_db: float | None = None) -> int:
    # Software gain: CLI/config se, warna voice_config.json default.
    if gain_db is None:
        try:
            gain_db = load_voice_config()["mic_gain_db"]
        except Exception:  # noqa: BLE001 — config must never kill the loop
            gain_db = VOICE_CONFIG_DEFAULTS["mic_gain_db"]
    applied = set_mic_gain(gain_db)
    model = load_wake_model()
    for attempt in range(10):                 # mic may be busy at boot
        try:
            pa, stream, rate = open_mic()
            _warmup(stream, rate)
            break
        except Exception as exc:  # noqa: BLE001
            logger.warning("microphone unavailable (%s) â€” retrying in 5s", exc)
            time.sleep(5)
    else:
        logger.error("no microphone available â€” voice listener stopped")
        return 3
    logger.info("listening for '%s' (threshold %.2f, need %d, mic %s Hz, lang %s, gain +%.1f dB)",
                WAKE_WORD, threshold, patience, rate, language, applied)
    # Tray + hotkeys AFTER the mic is up (both degrade to a log line if a
    # library is missing — the listener itself never dies because of them).
    if with_hotkeys:
        install_hotkeys(server, token, ptt_hotkey)
    if with_tray:
        start_tray(server, token, ptt_hotkey)
    if use_tts:
        init_engine()       # persistent TTS engine (fail = legacy fallback)
        speak("Jarvis is listening.")
        # The greeting contains the wake word â€” its speaker echo would
        # immediately re-trigger detection (observed: wake 5s later).
        _drain(stream, 3.0)
    logger.info("scanning for wake word now")

    interrupted = False
    cycles = 0
    try:
        while True:
            try:
                if _CTRL["quit"]:
                    logger.info("quit requested — listener stopping")
                    break
                if _REPLY_Q:
                    # Background dispatch ka jawab aa chuka hai — turant
                    # bol do, phir wake scan (mic loop kabhi block nahi).
                    _flush_replies(stream)
                if _CTRL["muted"]:
                    _drain(stream, 0.4)
                    time.sleep(0.2)
                    continue
                if _CTRL["ptt"]:
                    _CTRL["ptt"] = False
                    detected, noise, pre_pcm, pre_text, pre_lang = (
                        True, 30.0, b"", None, language)
                    _T0 = time.perf_counter()
                    logger.info("push-to-talk — recording without wake word")
                else:
                    detected, noise, pre_pcm, pre_text, pre_lang = wait_for_wake(
                        stream, model, rate, threshold, patience, language)
                    if _CTRL["quit"]:
                        break
                    if _CTRL["muted"]:
                        # muted while waiting — swallow this wake silently
                        logger.info("wake swallowed (mic muted)")
                        continue
                if not detected:
                    break
                logger.info("wake word detected")
                _T0 = time.perf_counter()
                # Order matters: drop the wake-word tail, THEN chime and
                # keep its ring-down â€” any post-wake "calibration" lands
                # on the user's command and inflates the threshold. The
                # noise floor comes from wait_for_wake instead.
                wake_tail = _drain(stream, 0.3)
                chime()
                _latency_set("wake", _latency_ms_since(_T0))
                ringdown = _drain(stream, 0.5)
                pcm, speech_s = record_command(
                    stream, rate, noise=noise,
                    prefix=pre_pcm + wake_tail + ringdown,
                    # Agar command wake-phrase ke saath hi mil chuki hai toh
                    # 8s wait ki zaroorat nahi — waise bhi STT skip hoga.
                    max_seconds=0.01 if pre_text else max_seconds)
                _save_wake_audio(pcm, rate, "pre" if pre_text else "cmd")
                if speech_s < 0.4 and not pre_pcm:
                    # Echo tail / noise, not a command â€” don't waste a
                    # network round trip where Google hallucinates junk.
                    # 0.4s (was 0.8): a quick "hello" is only ~0.5s of
                    # speech at this mic's low gain.
                    logger.info("capture too short (%.1fs of speech) â€” skipping STT",
                                speech_s)
                    if use_tts:
                        # Chup rehna user ko lagta hai "bola hi nahi" —
                        # seedha bolen ke dobara bolen (drain apni awaz
                        # ka echo wake dobara na kare).
                        speak("Sorry, I did not catch that. "
                              "Please say it again.")
                        _drain(stream, 3.0)
                    if once:
                        break
                    continue
                try:
                    if pre_text:
                        # Command wake ke saath hi aayi — soft path ka STT
                        # dobara mat karao (Google call + 2-5s bachao).
                        text, used_lang = pre_text, pre_lang
                        logger.info("command came with the wake phrase")
                    else:
                        text, used_lang = transcribe(pcm, rate, language)
                except RuntimeError as exc:
                    logger.error("%s", exc)
                    speak("My speech service is unavailable right now.")
                    _drain(stream, 3.0)       # kill the echo loop
                    continue
                if not text:
                    logger.info("nothing understood (tried %s)",
                                ", ".join(dict.fromkeys([language, *STT_LANG_CASCADE])))
                    # Awaz pakdi gayi par samjhi nahi — clip sun kar
                    # decide: accent, background ya mic level ka masla.
                    _save_debug_clip(pcm, rate, "stt_empty")
                    speak("I did not catch that.")
                    _drain(stream, 3.0)       # its echo re-triggered wake
                    if once:
                        break
                    continue
                logger.info("heard (%s): %s", used_lang, text)
                t_ready = time.perf_counter()
                # Pehle local fast path — app/URL/chitchat 0 second me.
                fast = local_command(text, used_lang)
                if fast is not None:
                    _latency_set("dispatch", _latency_ms_since(t_ready))
                    if _T0 is not None:
                        _latency_set("e2e", _latency_ms_since(_T0))
                    _log_latency()
                    logger.info("local reply: %s", fast)
                    record_command_history(text, fast)
                    if use_tts:
                        speak(fast)
                        _drain(stream, 3.0)   # apni awaz dobara wake na kare
                    else:
                        print(fast)
                    if once:
                        break
                    continue
                _latency_set("ack", _latency_ms_since(t_ready))
                if not once:
                    # Background dispatch PEHLE start karo — server call
                    # ack playback ke saath overlap hoti hai (e2e bachta
                    # hai), jawab _REPLY_Q se flush hoga.
                    threading.Thread(target=_dispatch_bg, daemon=True,
                                     args=(server, token, text, used_lang),
                                     name="voice-dispatch").start()
                if use_tts:
                    # Spec: samajhne par TURANT ack — user ko pata chale
                    # ke Jarvis ne sun liya; asli kaam background me chalega.
                    # Warna chupi hui wait hi "no response" lagti thi.
                    ack = "Samajh gaya. Main kaam shuru kar raha hoon."
                    logger.info("ack: %s", ack)
                    speak(ack)
                    # Echo guard (bugfix 2026-12-21): ack ke bina drain
                    # wake-scan echo ko turant score karta tha — observed
                    # phantom wake ~4s after EVERY ack (score 0.99 on our
                    # own voice) → junk capture → server spam loop.
                    _drain(stream, 3.0)
                if once:
                    # CLI/test path: yahan jawab aane tak rukna zaroori hai.
                    t_srv = time.perf_counter()
                    reply = run_command_on_server(
                        server, token, text, locale=_locale_for(used_lang))
                    _latency_set("server", _latency_ms_since(t_srv))
                    if _T0 is not None:
                        _latency_set("e2e", _latency_ms_since(_T0))
                    _log_latency()
                    logger.info("reply: %s", reply)
                    record_command_history(text, reply)
                    if use_tts:
                        speak(reply)
                        _drain(stream, 3.0)
                    else:
                        print(reply)
                    break
                # Background dispatch already started above (ack overlap).
            except MicStalled as exc:
                # Self-heal: a stale endpoint handle is silently dead.
                # Reopening picks up the current default device.
                logger.warning("%s â€” reopening microphone", exc)
                try:
                    stream.close()
                    pa.terminate()
                except Exception:  # noqa: BLE001
                    pass
                for _ in range(5):
                    try:
                        pa, stream, rate = open_mic()
                        _warmup(stream, rate)
                        _drain(stream, 0.5)
                        logger.info("microphone reopened at %s Hz", rate)
                        break
                    except Exception as exc2:  # noqa: BLE001
                        logger.warning("reopen failed (%s) â€” retrying", exc2)
                        time.sleep(3)
                else:
                    logger.error("microphone unavailable â€” listener stopped")
                    return 4
                continue
            except Exception as exc:  # noqa: BLE001 â€” a hiccup must not kill her
                cycles += 1
                logger.exception("listen cycle failed (%s)", exc)
                if cycles >= 25:
                    logger.error("too many failures â€” giving up")
                    break
                time.sleep(2)
                continue
            cycles = 0
    except KeyboardInterrupt:
        interrupted = True
        logger.info("stopped by user")
    finally:
        close_engine()
        try:
            stream.close()
        except Exception:  # noqa: BLE001
            pass
        pa.terminate()
    return 0 if interrupted else 0


# ------------------------------------------------------------- self test
def self_test() -> int:
    """Verify everything except actual listening, so it is safe to run anywhere."""
    # INFO logs stderr par gaye toh PowerShell -Command ka exit code 1 ho
    # jata hai (NativeCommandError cosmetic) — self-test me file log kaafi.
    logging.disable(logging.INFO)
    ok = True

    def check(label: str, fn) -> None:
        nonlocal ok
        try:
            detail = fn()
            print(f"{label:<14}: OK" + (f" â€” {detail}" if detail else ""))
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"{label:<14}: FAIL â€” {type(exc).__name__}: {exc}")

    def cfg_check() -> str:
        cfg = load_config()
        if not cfg.get("token") or not cfg.get("server_url"):
            raise RuntimeError("not paired â€” run: python agent.py --pair")
        return f"server={cfg['server_url']}"

    def server_check() -> str:
        cfg = load_config()
        url = cfg["server_url"].rstrip("/") + "/api/v1/agents/desktop-jobs"
        req = urllib.request.Request(url, headers={"X-Agent-Token": cfg["token"]})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode() or "{}")
        if "jobs" not in data:
            raise RuntimeError("unexpected response â€” is this a JARVIS X server?")
        return "token accepted"

    def model_check() -> str:
        load_wake_model()
        return f"{WAKE_WORD} (onnx)"

    def mic_check() -> str:
        pa, stream, rate = open_mic()
        try:
            import numpy as np

            peak, total, n = 0, 0.0, 0
            t0 = time.time()
            while time.time() - t0 < 2.0:
                pcm = stream.read(CHUNK, exception_on_overflow=False)
                arr = np.frombuffer(pcm, dtype=np.int16)
                if arr.size:
                    peak = max(peak, int(np.max(np.abs(arr))))
                    total += float(np.sqrt(np.mean(
                        arr.astype(np.float32) ** 2)))
                    n += 1
        finally:
            stream.close()
            pa.terminate()
        avg = total / max(n, 1)
        # A speaking voice on this machine measured peak ~1500 and was
        # transcribed fine; SAPI-clear speech is ~30000. Below 800 the
        # user is too far from the mic or Windows input gain is low.
        if peak < 800:
            level = (f"TOO QUIET (peak {peak}) — Windows Sound > Input "
                     "me mic Volume 100 aur +20dB Boost lagayen, aur "
                     "check karte waqt BOLTE rahein")
        else:
            level = f"levels OK (peak {peak}, noise RMS {avg:.0f})"
        return f"{rate} Hz, {level}"

    def stt_check() -> str:
        import speech_recognition as sr  # noqa: F401
        return "free Google Web Speech (needs internet)"

    def tts_check() -> str:
        if not IS_WINDOWS:
            return "not Windows â€” replies are printed"
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "Add-Type -AssemblyName System.Speech;"
             "$v=(New-Object System.Speech.Synthesis.SpeechSynthesizer)"
             ".GetInstalledVoices();"
             "if($v.Count -eq 0){'NONE'}else{$v[0].VoiceInfo.Name}"],
            timeout=30, capture_output=True, text=True,
        )
        name = (out.stdout or "").strip()
        if not name or name == "NONE":
            raise RuntimeError("no Windows voice installed")
        return name

    def engine_check() -> str:
        engine = TTSEngine()
        try:
            if not engine.start():
                raise RuntimeError(engine.last_error or "spawn failed")
            state = engine.state()
            if state == "":
                raise RuntimeError("no STATE response")
            saved = load_voice_settings()
            return (f"ready ({state}, rate {saved['rate']}, "
                    f"volume {saved['volume']})")
        finally:
            engine.close()

    def wakecfg_check() -> str:
        s = resolve_wake_settings()
        yt = "yt-dlp on" if _yt_available() else "yt-dlp off"
        return (f"threshold {s['threshold']}, need {s['patience']}, "
                f"stt {s['language']}, ptt {s['ptt_hotkey'].upper()}, "
                f"gain +{s['gain_db']:.0f}dB, {yt}")

    check("config", cfg_check)
    check("wake settings", wakecfg_check)
    check("server", server_check)
    check("wake model", model_check)
    check("microphone", mic_check)
    check("transcribe", stt_check)
    check("speak", tts_check)
    check("tts engine", engine_check)

    print("SELF-TEST PASSED" if ok else "SELF-TEST FAILED")
    return 0 if ok else 1


def list_mics() -> int:
    """`--list-mics`: input devices + kaun sa mic_device config se pick
    hua (Phase 2 selection ka user-facing view)."""
    try:
        import pyaudio
    except ImportError:
        print("PyAudio not installed — mic listing unavailable.")
        return 1
    try:
        pref = str(load_voice_config().get("mic_device", "") or "")
    except Exception:  # noqa: BLE001
        pref = ""
    print(f"mic_device config: {pref or '(auto)'}")
    pa = pyaudio.PyAudio()
    try:
        try:
            default = pa.get_default_input_device_info().get("index", -1)
        except Exception:  # noqa: BLE001 — koi default hi nahi
            default = -1
        pref_num = pref.lstrip("-").isdigit()
        for i in _input_devices(pa):
            try:
                name = str(pa.get_device_info_by_index(i).get("name", ""))
            except Exception:  # noqa: BLE001
                continue
            live = _mic_live(pa, i, seconds=0.6)
            marks = []
            if i == default:
                marks.append("default")
            if pref and ((pref_num and int(pref) == i)
                         or (not pref_num and pref.lower() in name.lower())):
                marks.append("SELECTED")
            print(f"  [{i:>3}] {name}  {'LIVE' if live else 'silent'}"
                  f"{'  ' + ' '.join(marks) if marks else ''}")
    finally:
        pa.terminate()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="JARVIS X always-on voice listener")
    parser.add_argument("--server", default="",
                        help="backend URL (defaults to the paired server)")
    parser.add_argument("--lang", default="",
                        help="transcription language (default: voice_config.json, en-IN)")
    parser.add_argument("--threshold", type=float, default=None,
                        help="wake-word sensitivity 0.1â€“0.9 (lower = more sensitive)")
    parser.add_argument("--patience", type=int, default=None,
                        help="hits required within ~2.5s (higher = fewer false alarms)")
    parser.add_argument("--max-seconds", type=float, default=8.0,
                        help="longest command to record")
    parser.add_argument("--once", action="store_true",
                        help="answer one command and exit (for testing)")
    parser.add_argument("--text", default="",
                        help="skip the mic: run this typed command, speak the reply, exit")
    parser.add_argument("--no-speak", action="store_true",
                        help="print replies instead of speaking them")
    parser.add_argument("--no-tray", action="store_true",
                        help="skip the system-tray icon")
    parser.add_argument("--no-hotkeys", action="store_true",
                        help="skip global hotkeys (mute / push-to-talk / e-stop)")
    parser.add_argument("--history", action="store_true",
                        help="print recent voice commands and exit")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--list-mics", action="store_true",
                        help="input mic devices + current mic_device pick")
    parser.add_argument("--approve", action="store_true",
                        help="WhatsApp flow: approval already given (CLI)")
    args = parser.parse_args(argv)

    if args.approve:
        wa_flow.AUTO_APPROVE = True

    if args.list_mics:
        return list_mics()

    if args.self_test:
        return self_test()

    if args.history:
        return show_history()

    cfg = load_config()
    server = (args.server or cfg.get("server_url") or "").rstrip("/")
    token = cfg.get("token") or ""
    if not server or not token:
        print("Not paired. Run: python agent.py --pair")
        return 2
    wake = resolve_wake_settings(args.threshold, args.patience, args.lang)

    if args.text:
        # Bypass mic + wake word â€” direct command path (also the test hook).
        logger.info("text command: %s", args.text)
        # Same order as the live loop: local fast path first (0 seconds),
        # server only when the command really needs the AI.
        t_disp = time.perf_counter()
        fast = local_command(args.text, wake["language"])
        if fast is not None:
            _latency_set("dispatch", _latency_ms_since(t_disp))
            _log_latency()
            logger.info("local reply: %s", fast)
            reply = fast
        else:
            t_srv = time.perf_counter()
            reply = run_command_on_server(server, token, args.text)
            _latency_set("server", _latency_ms_since(t_srv))
            _log_latency()
        logger.info("reply: %s", reply)
        if args.no_speak:
            print(reply)
        else:
            speak(reply)
            close_engine()
        # yt-dlp thread = daemon — process exit use maar deta hai. --text
        # one-shot test me E2E proof ke liye wait karo (search tab toh 0s
        # me khul hi chuka hota hai; ye sirf watch-tab proof ke liye).
        if _YT_THREAD is not None:
            _YT_THREAD.join(timeout=40)
            if _YT_THREAD.is_alive():
                logger.info("--text: yt-dlp still resolving at exit — "
                            "search tab is already open")
        return 0

    if not acquire_lock("voice"):
        logger.info("another voice listener is already running â€” exiting")
        print("A Hey-Jarvis listener is already running.")
        return 0
    try:
        return run_voice_loop(
            server, token,
            language=wake["language"],
            threshold=wake["threshold"],
            patience=wake["patience"],
            max_seconds=args.max_seconds,
            once=args.once,
            use_tts=not args.no_speak,
            with_tray=not args.no_tray,
            with_hotkeys=not args.no_hotkeys,
            ptt_hotkey=wake["ptt_hotkey"],
        )
    except Exception:
        # A crash must land in voice.log â€” a silent black-box listener is
        # exactly the failure mode this file logging exists to prevent.
        logger.exception("voice listener crashed")
        return 1
    finally:
        release_lock("voice")


if __name__ == "__main__":
    raise SystemExit(main())
