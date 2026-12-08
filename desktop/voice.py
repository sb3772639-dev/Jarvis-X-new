"""JARVIS X — always-on "Hey Jarvis" voice listener.

How it works
------------
1. The wake word ("hey_jarvis") is detected **locally** with openWakeWord /
   onnxruntime. Nothing is sent anywhere until the wake word is heard.
2. Your command is recorded, transcribed with the free Google Web Speech API
   (this part DOES use the internet — see limits below).
3. The transcript is POSTed to the JARVIS X backend, which runs it through the
   normal orchestrator: injection guard, RBAC, approval gates, audit log and
   emergency stop all still apply.
4. The reply is spoken back with the Windows text-to-speech voices installed
   on this PC (fully offline).

Honest limits — also documented in docs/KNOWN_GAPS.md
-----------------------------------------------------
* Wake-word detection: 100% local, offline, no account, no key.
* Transcription: free Google Web Speech API — needs internet, and the audio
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
import json
import logging
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import locks

IS_WINDOWS = sys.platform == "win32"

# Kept alive for the whole process so the OS cannot drop the lock.
_LOCK_HANDLE = None
WAKE_WORD = "hey_jarvis"
SAMPLE_RATE = 16000          # openWakeWord expects 16 kHz
CHUNK = 1280                 # 80 ms @ 16 kHz — the frame size it wants

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [voice] %(message)s",
)
logger = logging.getLogger("jarvis.voice")

CONFIG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "JarvisX"


def _ensure_file_logging() -> None:
    """The Startup entry runs us under pythonw.exe, where stderr does not
    exist — without this, a background listener would be completely silent."""
    if sys.stderr is not None:
        return
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(CONFIG_DIR / "voice.log", encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s [voice] %(message)s"))
        logger.addHandler(handler)
        logger.propagate = False
    except Exception:  # noqa: BLE001 — logging must never break listening
        pass


_ensure_file_logging()


# ------------------------------------------------------------------ config
def load_config() -> dict:
    """Read the pairing written by agent.py (no import coupling)."""
    path = CONFIG_DIR / "agent.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 — missing/corrupt config is normal
        logger.warning("no usable agent config (%s)", exc)
        return {}


# ------------------------------------------------------------------ audio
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


def open_mic():
    """Open the default microphone, preferring 16 kHz."""
    import pyaudio

    pa = pyaudio.PyAudio()
    try:
        dev_rate = int(pa.get_default_input_device_info().get("defaultSampleRate", 0))
    except Exception:  # noqa: BLE001 — no default device info
        dev_rate = 0

    stream = None
    rate = 0
    for candidate in [SAMPLE_RATE, dev_rate, 44100, 48000]:
        if not candidate:
            continue
        try:
            stream = pa.open(
                format=pyaudio.paInt16,
                channels=1,
                rate=int(candidate),
                input=True,
                frames_per_buffer=CHUNK,
            )
            rate = int(candidate)
            break
        except Exception as exc:  # noqa: BLE001 — device may not support rate
            logger.debug("mic refused %s Hz (%s)", candidate, exc)
    if stream is None:
        pa.terminate()
        raise RuntimeError("no microphone could be opened")
    return pa, stream, rate


def _drain(stream, seconds: float) -> None:
    """Throw away audio (used after speaking so playback cannot re-trigger)."""
    end = time.time() + seconds
    while time.time() < end:
        try:
            stream.read(CHUNK, exception_on_overflow=False)
        except Exception:  # noqa: BLE001
            return


def record_command(stream, rate: int, max_seconds: float = 8.0,
                   silence_seconds: float = 1.3) -> bytes:
    """Record until the speaker pauses, with an adaptive noise threshold."""
    ambient: list[float] = []
    until = time.time() + 0.3
    while time.time() < until:
        ambient.append(_rms(stream.read(CHUNK, exception_on_overflow=False)))
    noise = sorted(ambient)[len(ambient) // 2] if ambient else 0.0
    threshold = max(400.0, noise * 4.0)

    frames: list[bytes] = []
    started = False
    silent = 0.0
    t0 = time.time()
    while time.time() - t0 < max_seconds:
        pcm = stream.read(CHUNK, exception_on_overflow=False)
        frames.append(pcm)
        if _rms(pcm) >= threshold:
            started = True
            silent = 0.0
        elif started:
            silent += CHUNK / float(rate)
            if silent >= silence_seconds:
                break
    return b"".join(frames)


# --------------------------------------------------------------- wake word
def load_wake_model():
    """Download the model on first run, then load it with ONNX Runtime."""
    import openwakeword
    from openwakeword import Model
    from openwakeword.utils import download_models

    models_dir = Path(openwakeword.__file__).resolve().parent / "resources" / "models"
    if not (models_dir / "hey_jarvis_v0.1.onnx").exists():
        logger.info("downloading wake-word model (one time)…")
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


def wait_for_wake(stream, model, rate: int, threshold: float, patience: int) -> bool:
    """Block until the wake word is heard `patience` frames in a row."""
    above = 0
    while True:
        pcm = stream.read(CHUNK, exception_on_overflow=False)
        score = _score(model.predict(_to_16k(pcm, rate)), WAKE_WORD)
        if score >= threshold:
            above += 1
            if above >= patience:
                return True
        else:
            above = 0


# ------------------------------------------------------------- speech out
def _speakable(text: str) -> str:
    """Strip markdown so the voice does not read out 'asterisk asterisk'."""
    text = re.sub(r"[#*_`>~|]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:1500]


def speak(text: str, voice: str | None = None) -> None:
    """Speak with a Windows voice. Offline. Never raises."""
    text = _speakable(text or "")
    if not text:
        return
    if not IS_WINDOWS:
        print(text)
        return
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
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            timeout=60, capture_output=True,
        )
    except Exception as exc:  # noqa: BLE001 — a mute speaker must not kill the loop
        logger.warning("could not speak (%s)", exc)
        print(text)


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
def transcribe(pcm: bytes, rate: int, language: str) -> str:
    """Free Google Web Speech transcription. Empty string = not understood."""
    import speech_recognition as sr

    if not pcm or len(pcm) < rate:      # less than a second of audio
        return ""
    rec = sr.Recognizer()
    rec.operation_timeout = 20           # never hang forever on the network
    try:
        return (rec.recognize_google(sr.AudioData(pcm, rate, 2),
                                     language=language) or "").strip()
    except sr.UnknownValueError:
        return ""
    except sr.RequestError as exc:
        raise RuntimeError(f"speech service unavailable ({exc})") from exc


# -------------------------------------------------------------- the server
def run_command_on_server(server: str, token: str, text: str,
                          locale: str | None = None, timeout: int = 90) -> str:
    """POST the transcript and return words to speak back."""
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
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return ("I am not paired with the JARVIS X server any more. "
                    "Run pairing again.")
        logger.error("server rejected the command: HTTP %s", exc.code)
        return f"The server refused that command, HTTP {exc.code}."
    except Exception as exc:  # noqa: BLE001
        logger.error("server unreachable: %s", exc)
        return "I could not reach the JARVIS X server."

    reply = (data.get("reply") or "").strip()
    if data.get("emergency_stop"):
        return reply or "Emergency stop is active, so I am not running anything."
    if not reply:
        return "I have no answer for that."
    return reply


def acquire_lock(name: str) -> bool:
    """Single-instance guard: two listeners would fight over the microphone.

    Uses an OS-level lock (see ``locks.py``) — a PID file alone is unsafe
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
                   threshold: float = 0.5, patience: int = 2,
                   max_seconds: float = 8.0, once: bool = False,
                   use_tts: bool = True) -> int:
    model = load_wake_model()
    for attempt in range(10):                 # mic may be busy at boot
        try:
            pa, stream, rate = open_mic()
            break
        except Exception as exc:  # noqa: BLE001
            logger.warning("microphone unavailable (%s) — retrying in 5s", exc)
            time.sleep(5)
    else:
        logger.error("no microphone available — voice listener stopped")
        return 3
    logger.info("listening for '%s' (threshold %.2f, mic %s Hz, lang %s)",
                WAKE_WORD, threshold, rate, language)
    if use_tts:
        speak("Jarvis is listening.")

    interrupted = False
    cycles = 0
    try:
        while True:
            try:
                if not wait_for_wake(stream, model, rate, threshold, patience):
                    break
                logger.info("wake word detected")
                chime()
                _drain(stream, 0.3)           # drop the tail of "Hey Jarvis"
                pcm = record_command(stream, rate, max_seconds=max_seconds)
                try:
                    text = transcribe(pcm, rate, language)
                except RuntimeError as exc:
                    logger.error("%s", exc)
                    speak("My speech service is unavailable right now.")
                    continue
                if not text:
                    logger.info("nothing understood")
                    speak("I did not catch that.")
                    if once:
                        break
                    continue
                logger.info("heard: %s", text)
                reply = run_command_on_server(server, token, text)
                logger.info("reply: %s", reply)
                if use_tts:
                    speak(reply)
                    _drain(stream, 2.0)        # ignore our own voice on the mic
                else:
                    print(reply)
                if once:
                    break
            except Exception as exc:  # noqa: BLE001 — a hiccup must not kill her
                cycles += 1
                logger.exception("listen cycle failed (%s)", exc)
                if cycles >= 25:
                    logger.error("too many failures — giving up")
                    break
                time.sleep(2)
                continue
            cycles = 0
    except KeyboardInterrupt:
        interrupted = True
        logger.info("stopped by user")
    finally:
        try:
            stream.close()
        except Exception:  # noqa: BLE001
            pass
        pa.terminate()
    return 0 if interrupted else 0


# ------------------------------------------------------------- self test
def self_test() -> int:
    """Verify everything except actual listening, so it is safe to run anywhere."""
    ok = True

    def check(label: str, fn) -> None:
        nonlocal ok
        try:
            detail = fn()
            print(f"{label:<14}: OK" + (f" — {detail}" if detail else ""))
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"{label:<14}: FAIL — {type(exc).__name__}: {exc}")

    def cfg_check() -> str:
        cfg = load_config()
        if not cfg.get("token") or not cfg.get("server_url"):
            raise RuntimeError("not paired — run: python agent.py --pair")
        return f"server={cfg['server_url']}"

    def server_check() -> str:
        cfg = load_config()
        url = cfg["server_url"].rstrip("/") + "/api/v1/agents/desktop-jobs"
        req = urllib.request.Request(url, headers={"X-Agent-Token": cfg["token"]})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode() or "{}")
        if "jobs" not in data:
            raise RuntimeError("unexpected response — is this a JARVIS X server?")
        return "token accepted"

    def model_check() -> str:
        load_wake_model()
        return f"{WAKE_WORD} (onnx)"

    def mic_check() -> str:
        pa, stream, rate = open_mic()
        stream.read(CHUNK, exception_on_overflow=False)
        stream.close()
        pa.terminate()
        return f"{rate} Hz"

    def stt_check() -> str:
        import speech_recognition as sr  # noqa: F401
        return "free Google Web Speech (needs internet)"

    def tts_check() -> str:
        if not IS_WINDOWS:
            return "not Windows — replies are printed"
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

    check("config", cfg_check)
    check("server", server_check)
    check("wake model", model_check)
    check("microphone", mic_check)
    check("transcribe", stt_check)
    check("speak", tts_check)

    print("SELF-TEST PASSED" if ok else "SELF-TEST FAILED")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="JARVIS X always-on voice listener")
    parser.add_argument("--server", default="",
                        help="backend URL (defaults to the paired server)")
    parser.add_argument("--lang", default="en-US",
                        help="transcription language: en-US (default) or ur-PK")
    parser.add_argument("--threshold", type=float, default=0.5,
                        help="wake-word sensitivity 0.1–0.9 (lower = more sensitive)")
    parser.add_argument("--patience", type=int, default=2,
                        help="consecutive frames required (higher = fewer false alarms)")
    parser.add_argument("--max-seconds", type=float, default=8.0,
                        help="longest command to record")
    parser.add_argument("--once", action="store_true",
                        help="answer one command and exit (for testing)")
    parser.add_argument("--no-speak", action="store_true",
                        help="print replies instead of speaking them")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    cfg = load_config()
    server = (args.server or cfg.get("server_url") or "").rstrip("/")
    token = cfg.get("token") or ""
    if not server or not token:
        print("Not paired. Run: python agent.py --pair")
        return 2

    if not acquire_lock("voice"):
        logger.info("another voice listener is already running — exiting")
        print("A Hey-Jarvis listener is already running.")
        return 0
    try:
        return run_voice_loop(
            server, token,
            language=args.lang,
            threshold=args.threshold,
            patience=args.patience,
            max_seconds=args.max_seconds,
            once=args.once,
            use_tts=not args.no_speak,
        )
    finally:
        release_lock("voice")


if __name__ == "__main__":
    raise SystemExit(main())
