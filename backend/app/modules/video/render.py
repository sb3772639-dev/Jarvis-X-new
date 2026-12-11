"""Video assembly — frames + audio → MP4, plus SRT subtitles.

Captions are burned in as per-chunk frames (the slide is re-rendered with
a caption bar for each word chunk), so no ffmpeg subtitle/libass filter is
required — imageio-ffmpeg's minimal build always works.

run() is synchronous and CPU-bound; call it via asyncio.to_thread().
"""
from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.modules.video import slides
from app.modules.video.tts import Narration

logger = logging.getLogger(__name__)

FPS = 30
MAX_CAPTION_CHARS = 42
MAX_CAPTION_WORDS = 7
SCENE_PAD = 0.45  # breathing room after each scene's narration


@dataclass
class SceneClip:
    narration: Narration
    heading: str
    body: str
    index: int
    total: int


def _chunks(words: list, duration: float, narration_text: str) -> list[tuple[str, float, float]]:
    """Return (caption, start, end) tuples covering the whole scene."""
    if words:
        # edge-tts occasionally repeats a word in consecutive boundaries
        deduped: list = []
        for w in words:
            if deduped and w.text.strip() == deduped[-1].text.strip():
                continue
            deduped.append(w)
        words = deduped
        out: list[list] = []
        cur: list = []
        for w in words:
            if cur and (len(cur) >= MAX_CAPTION_WORDS
                        or len(" ".join(x.text for x in cur + [w])) > MAX_CAPTION_CHARS):
                out.append(cur)
                cur = []          # start the next group — w is appended below
            cur.append(w)
        if cur:
            out.append(cur)
        chunks: list[tuple[str, float, float]] = []
        for i, grp in enumerate(out):
            start = max(0.0, grp[0].start - 0.05)
            end = grp[-1].end + 0.1
            chunks.append((" ".join(g.text for g in grp), start, end))
        # stretch each chunk until the next one starts (never overlap the
        # next caption); the last chunk ends at the scene end
        fixed: list[tuple[str, float, float]] = []
        for i, (txt, s, _e) in enumerate(chunks):
            nxt = chunks[i + 1][1] if i + 1 < len(chunks) else duration
            end = min(nxt, duration)
            if end - s < 0.3:
                end = min(s + 0.3, duration)
            fixed.append((txt, s, max(end, s)))
        if fixed and fixed[0][1] > 0:
            fixed.insert(0, ("", 0.0, fixed[0][1]))
        return fixed

    # No word timings (offline SAPI fallback): split text, split time evenly.
    tokens = narration_text.split()
    groups: list[list[str]] = []
    cur: list[str] = []
    for t in tokens:
        cur.append(t)
        if len(cur) >= MAX_CAPTION_WORDS:
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    if not groups:
        return []
    total_chars = sum(len(" ".join(g)) for g in groups) or 1
    chunks = []
    t = 0.0
    for g in groups:
        share = duration * len(" ".join(g)) / total_chars
        chunks.append((" ".join(g), t, t + share))
        t += share
    return chunks


def _fmt_srt(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, rem = divmod(ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(scenes: list[tuple[float, list[tuple[str, float, float]]]]) -> str:
    """scenes: [(scene_offset_seconds, [(caption, start, end), ...]), ...]"""
    entries: list[str] = []
    n = 1
    for offset, chunks in scenes:
        for caption, s, e in chunks:
            if not caption.strip():
                continue
            entries.append(
                f"{n}\n{_fmt_srt(offset + s)} --> {_fmt_srt(offset + e)}\n{caption}\n"
            )
            n += 1
    return "\n".join(entries)


def _ffmpeg_exe() -> str:
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run(scenes: list[SceneClip], out_dir: Path, workdir: Path) -> tuple[Path, Path, float]:
    """Render the final MP4 + SRT. Returns (video, srt, duration_seconds)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = workdir / "frames"
    frames.mkdir(parents=True, exist_ok=True)

    video_lines: list[str] = []
    audio_lines: list[str] = []
    srt_scenes: list[tuple[float, list[tuple[str, float, float]]]] = []

    offset = 0.0
    for clip in scenes:
        narration = clip.narration
        scene_dur = narration.duration + SCENE_PAD
        audio_lines.append(f"file '{narration.audio_path.as_posix()}'")

        chunks = _chunks(narration.words, scene_dur, "")
        if not chunks:
            chunks = [("", 0.0, scene_dur)]
        # cover any leading gap before the first caption
        if chunks[0][1] > 0.01:
            chunks.insert(0, ("", 0.0, chunks[0][1]))
        # and any trailing gap after the last caption
        if chunks[-1][2] < scene_dur - 0.01:
            chunks.append(("", chunks[-1][2], scene_dur))
        srt_scenes.append((offset, chunks))

        for ci, (caption, cs, ce) in enumerate(chunks):
            img = slides.scene_slide(
                clip.heading, clip.body, clip.index, clip.total,
                caption=caption or None,
            )
            fpath = frames / f"f_{clip.index:02d}_{ci:03d}.png"
            slides.save(img, fpath)
            dur = max(0.1, ce - cs)
            video_lines.append(f"file '{fpath.as_posix()}'\nduration {dur:.3f}")

        offset += scene_dur

    # the concat demuxer ignores the final duration line — repeat last file
    if video_lines:
        last = video_lines[-1].split("\n")[0]
        video_lines.append(last)

    vlist = workdir / "video_concat.txt"
    alist = workdir / "audio_concat.txt"
    vlist.write_text("\n".join(video_lines), encoding="utf-8")
    alist.write_text("\n".join(audio_lines), encoding="utf-8")

    video_out = out_dir / "video.mp4"
    srt_out = out_dir / "captions.srt"
    srt_out.write_text(build_srt(srt_scenes), encoding="utf-8")

    cmd = [
        _ffmpeg_exe(), "-y",
        "-f", "concat", "-safe", "0", "-i", str(vlist),
        "-f", "concat", "-safe", "0", "-i", str(alist),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "128k",
        "-shortest", "-movflags", "+faststart",
        str(video_out),
    ]
    logger.info("ffmpeg render start (%d frames)", len(video_lines))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    if proc.returncode != 0 or not video_out.exists():
        tail = (proc.stderr or "")[-1200:]
        raise RuntimeError(f"ffmpeg failed: {tail}")

    # frames were only intermediates
    for f in frames.glob("*.png"):
        f.unlink(missing_ok=True)
    if frames.exists():
        frames.rmdir()
    logger.info("ffmpeg render done: %s (%.1f MB)",
                video_out, video_out.stat().st_size / 1e6)
    return video_out, srt_out, offset
