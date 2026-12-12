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
from collections import deque
from pathlib import Path

import locks

IS_WINDOWS = sys.platform == "win32"

# Kept alive for the whole process so the OS cannot drop the lock.
_LOCK_HANDLE = None
WAKE_WORD = "hey_jarvis"
# A wake hit must also be AUDIBLE: the model occasionally fires 0.9+ on
# near-silence (fan hum), which then records nothing and loops.
WAKE_MIN_RMS = 100.0
# A healthy mic never returns exact zeros (quiet room still measures
# RMS 1-5 from ADC noise). Sustained digital silence means the endpoint
# handle went stale (device change, sleep resume) — reopen the stream.
MIC_STALL_SECONDS = 8.0


class MicStalled(RuntimeError):
    """The microphone stream is returning digital silence."""
SAMPLE_RATE = 16000          # openWakeWord expects 16 kHz
CHUNK = 1280                 # 80 ms @ 16 kHz — the frame size it wants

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
    may not inherit the redirected files — either way console logs vanish
    and the listener becomes a black box. A file handler always works.
    """
    try:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(CONFIG_DIR / "voice.log", encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s [voice] %(message)s"))
        logger.addHandler(handler)
        # propagate stays on: interactive runs still mirror logs to stderr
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


def _drain(stream, seconds: float) -> bytes:
    """Throw away audio, but RETURN it (callers keep it as recording prefix)."""
    chunks: list[bytes] = []
    end = time.time() + seconds
    while time.time() < end:
        try:
            chunks.append(stream.read(CHUNK, exception_on_overflow=False))
        except Exception:  # noqa: BLE001
            break
    return b"".join(chunks)


def _warmup(stream, rate: int, max_seconds: float = 30.0) -> None:
    """Read away the digital silence a fresh WASAPI stream delivers.

    On this machine a newly opened input stream returns exact zeros for
    ~20-30s while the audio engine ramps up (observed: playback during
    that window registered as 'loudest 0'). A healthy mic never reads
    true zero — ADC noise measures RMS 1-5 — so the first non-zero chunk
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
                   silence_seconds: float = 1.3) -> tuple[bytes, float]:
    """Phase-2 capture: record until the speaker pauses.

    `prefix` (wake tail + calibration + chime ring-down) is prepended so
    no audio is ever lost; `noise` comes from `_calibrate` and sets the
    speech threshold. Returns (audio, seconds_of_detected_speech).
    """
    threshold = max(150.0, noise * 3.0)
    frames: list[bytes] = [prefix] if prefix else []
    t0 = time.time()
    started = False
    silent = 0.0
    speech_seconds = 0.0
    while time.time() - t0 < max_seconds:
        pcm = stream.read(CHUNK, exception_on_overflow=False)
        frames.append(pcm)
        if _rms(pcm) >= threshold:
            started = True
            silent = 0.0
            speech_seconds += CHUNK / float(rate)
        elif started:
            silent += CHUNK / float(rate)
            if silent >= silence_seconds:
                break
    return b"".join(frames), speech_seconds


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


def wait_for_wake(stream, model, rate: int, threshold: float,
                  patience: int) -> tuple[bool, float]:
    """Block until the wake word is heard `patience` times.

    Returns (detected, ambient_noise). The ambient floor is the median
    RMS of the last ~48s of scanning — measured BEFORE the user starts
    their command, it can never be inflated by the command itself the
    way a post-wake calibration pass does (observed: calibration landed
    on the first words of the command, threshold tripled, and the whole
    utterance registered as 0.0s of speech).

    Diagnostics: the best score seen is logged every few seconds, so a
    listener that "never triggers" shows in voice.log whether the mic is
    silent, the model is unsure, or the threshold is simply too high.

    Hits are counted in a sliding ~1.2s window instead of strictly
    back-to-back: Windows mic buffers drop frames between speech chunks,
    so a clear "Hey Jarvis" would score 0.98 on one frame and 0.0 on the
    next and never satisfy consecutive patience.
    """
    window = max(patience, int(1.2 * rate / CHUNK))   # chunks per ~1.2s
    hits: deque[bool] = deque(maxlen=window)
    recent_rms: deque[float] = deque(maxlen=max(1, int(1.0 * rate / CHUNK)))
    noise_floor: deque[float] = deque(maxlen=600)     # last ~48s of room
    chunks = 0
    best = 0.0
    best_rms = 0.0
    zeros = 0
    stall_chunks = max(1, int(MIC_STALL_SECONDS * rate / CHUNK))
    log_every = max(1, int(5 * rate / CHUNK))
    while True:
        pcm = stream.read(CHUNK, exception_on_overflow=False)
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
        # — gate on the loudest level seen in the last second instead.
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
            return True, noise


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
# Google's free recognizer is English-first; a Roman-Urdu speaker's spoken
# Urdu/Hindi often comes back empty on en-US. Try a small cascade and take
# the first transcription that understands the audio.
STT_LANG_CASCADE = ("en-US", "ur-PK", "hi-IN")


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


def transcribe(pcm: bytes, rate: int, language: str) -> tuple[str, str]:
    """Transcribe with language fallback. Returns (text, language_used).

    Empty text = the audio was heard but not understood in any language.
    Raises RuntimeError only when EVERY attempt hit a network/service error.
    """
    import speech_recognition as sr

    if not pcm or len(pcm) < rate:      # less than a second of audio
        return "", language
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
                return text, lang
            if text:
                logger.info("discarded noise hallucination from %s: %r", lang, text)
        except sr.UnknownValueError:
            continue                     # this language did not get it
        except sr.RequestError as exc:
            errors.append(f"{lang}: {exc}")
    if errors and len(errors) == len(tried):
        raise RuntimeError(
            "speech service unavailable (" + "; ".join(errors) + ")")
    return "", language


# -------------------------------------------------------------- the server
def run_command_on_server(server: str, token: str, text: str,
                          locale: str | None = None, timeout: int = 180) -> str:
    """POST the transcript and return words to speak back.

    Timeout is generous (180s): while a video renders, ffmpeg/Pillow
    saturate the CPU and Ollama queues the agent's LLM calls behind the
    video script — a reply can legitimately take 2+ minutes. Timing out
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
            _warmup(stream, rate)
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
        # The greeting contains the wake word — its speaker echo would
        # immediately re-trigger detection (observed: wake 5s later).
        _drain(stream, 3.0)
    logger.info("scanning for wake word now")

    interrupted = False
    cycles = 0
    try:
        while True:
            try:
                detected, noise = wait_for_wake(stream, model, rate,
                                                threshold, patience)
                if not detected:
                    break
                logger.info("wake word detected")
                # Order matters: drop the wake-word tail, THEN chime and
                # keep its ring-down — any post-wake "calibration" lands
                # on the user's command and inflates the threshold. The
                # noise floor comes from wait_for_wake instead.
                wake_tail = _drain(stream, 0.3)
                chime()
                ringdown = _drain(stream, 0.5)
                pcm, speech_s = record_command(
                    stream, rate, noise=noise,
                    prefix=wake_tail + ringdown,
                    max_seconds=max_seconds)
                if speech_s < 0.8:
                    # Echo tail / noise, not a command — don't waste a
                    # network round trip where Google hallucinates junk.
                    logger.info("capture too short (%.1fs of speech) — skipping STT",
                                speech_s)
                    if once:
                        break
                    continue
                try:
                    text, used_lang = transcribe(pcm, rate, language)
                except RuntimeError as exc:
                    logger.error("%s", exc)
                    speak("My speech service is unavailable right now.")
                    _drain(stream, 3.0)       # kill the echo loop
                    continue
                if not text:
                    logger.info("nothing understood (tried %s)",
                                ", ".join(dict.fromkeys([language, *STT_LANG_CASCADE])))
                    speak("I did not catch that.")
                    _drain(stream, 3.0)       # its echo re-triggered wake
                    if once:
                        break
                    continue
                logger.info("heard (%s): %s", used_lang, text)
                reply = run_command_on_server(
                    server, token, text, locale=_locale_for(used_lang))
                logger.info("reply: %s", reply)
                if use_tts:
                    speak(reply)
                    # Our own voice through the speakers re-triggers the
                    # wake model (observed: wake 1-3s after every reply,
                    # then an endless "nothing understood" loop). Deafen
                    # long enough for the echo to die.
                    _drain(stream, 3.0)
                else:
                    print(reply)
                if once:
                    break
            except MicStalled as exc:
                # Self-heal: a stale endpoint handle is silently dead.
                # Reopening picks up the current default device.
                logger.warning("%s — reopening microphone", exc)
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
                        logger.warning("reopen failed (%s) — retrying", exc2)
                        time.sleep(3)
                else:
                    logger.error("microphone unavailable — listener stopped")
                    return 4
                continue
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
    parser.add_argument("--text", default="",
                        help="skip the mic: run this typed command, speak the reply, exit")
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

    if args.text:
        # Bypass mic + wake word — direct command path (also the test hook).
        logger.info("text command: %s", args.text)
        reply = run_command_on_server(server, token, args.text)
        logger.info("reply: %s", reply)
        if args.no_speak:
            print(reply)
        else:
            speak(reply)
        return 0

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
    except Exception:
        # A crash must land in voice.log — a silent black-box listener is
        # exactly the failure mode this file logging exists to prevent.
        logger.exception("voice listener crashed")
        return 1
    finally:
        release_lock("voice")


if __name__ == "__main__":
    raise SystemExit(main())
