"""Voiceover synthesis.

Primary: edge-tts (free Microsoft neural voices, needs internet) — it also
returns word boundaries, which drive the subtitle timings.
Fallback: Windows SAPI (offline, English only) — timings are then estimated
from character counts by the renderer.
"""
from __future__ import annotations

import logging
import wave
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# Roman Urdu is Latin script — the Urdu neural voice expects Urdu script,
# so Roman Urdu narration rides the English voice (standard practice).
VOICES = {
    "en": "en-US-AriaNeural",
    "roman_ur": "en-US-AriaNeural",
    "ur": "ur-PK-UrduNeural",
}

# A narration scene is normally synthesised in 5-15s; a rate-limited or
# flaky network can stall the stream indefinitely (the job then sits on
# "Voiceover X/5" forever). 60s is generous — after that we fall back to
# the offline Windows SAPI voice instead of hanging the whole render.
EDGE_TTS_TIMEOUT = 60.0


@dataclass
class WordTick:
    start: float   # seconds from scene start
    end: float
    text: str


@dataclass
class Narration:
    audio_path: Path
    duration: float
    words: list[WordTick] = field(default_factory=list)
    engine: str = "edge-tts"


async def synthesize(text: str, out_base: Path, language: str = "en",
                     voice: str | None = None) -> Narration:
    """Synthesize one scene's narration; returns audio path + word timings."""
    chosen = voice or VOICES.get(language, VOICES["en"])
    try:
        return await _edge_tts(text, out_base, chosen)
    except Exception as exc:  # noqa: BLE001 — fall back to offline SAPI
        logger.warning("edge-tts failed (%s) — falling back to Windows SAPI", exc)
        return await _sapi(text, out_base)


async def _edge_tts(text: str, out_base: Path, voice: str) -> Narration:
    import asyncio

    import edge_tts

    out = out_base.with_suffix(".mp3")
    # edge-tts 7.x defaults to SentenceBoundary — word-level timings drive
    # the subtitles, so ask for WordBoundary explicitly.
    communicate = edge_tts.Communicate(text, voice, boundary="WordBoundary")
    words: list[WordTick] = []

    async def _stream() -> None:
        with open(out, "wb") as fh:
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    fh.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":
                    # edge-tts offsets are 100-nanosecond ticks
                    start = chunk["offset"] / 1e7
                    dur = chunk["duration"] / 1e7
                    words.append(WordTick(start, start + dur, str(chunk["text"])))

    # Rate-limiting or a flaky network can stall the stream forever — a hung
    # job shows "Voiceover X/5" for all eternity. Timeout -> caller falls
    # back to the offline Windows SAPI voice.
    await asyncio.wait_for(_stream(), timeout=EDGE_TTS_TIMEOUT)

    if not out.exists() or out.stat().st_size == 0:
        raise RuntimeError("edge-tts produced empty audio")
    duration = _audio_duration(out)
    # give the last word room to breathe
    if words:
        duration = max(duration, words[-1].end + 0.3)
    return Narration(out, duration, words, engine="edge-tts")


async def _sapi(text: str, out_base: Path) -> Narration:
    """Offline fallback: Windows speech synthesis to WAV (English voices)."""
    import asyncio
    import tempfile

    out = out_base.with_suffix(".wav")
    # PowerShell script written to a temp file to dodge quoting issues.
    ps = (
        "Add-Type -AssemblyName System.Speech\n"
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer\n"
        f"$s.SetOutputToWaveFile('{out.as_posix()}')\n"
        f"$s.Speak(@'\n{text}\n'@)\n"
        "$s.Dispose()\n"
    )
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False,
                                     encoding="utf-8") as fh:
        fh.write(ps)
        script_path = fh.name
    proc = await asyncio.create_subprocess_exec(
        "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
        "-File", script_path,
    )
    await proc.wait()
    if proc.returncode != 0 or not out.exists():
        raise RuntimeError("Windows SAPI synthesis failed")
    duration = _audio_duration(out)
    return Narration(out, duration, [], engine="sapi")


def _audio_duration(path: Path) -> float:
    """Duration in seconds — wave header for WAV, ffmpeg banner for MP3."""
    if path.suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as wf:
            return wf.getnframes() / wf.getframerate()
    import subprocess

    import imageio_ffmpeg

    proc = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-i", str(path)],
        capture_output=True, text=True, timeout=60,
    )
    m = __import__("re").search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", proc.stderr)
    if not m:
        raise RuntimeError(f"cannot read duration of {path.name}")
    h, mi, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return h * 3600 + mi * 60 + s
