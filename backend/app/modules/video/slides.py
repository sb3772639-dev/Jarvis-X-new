"""Slide image rendering — 1920x1080 frames for the video.

Dark gradient background, bold heading, wrapped body text, optional
burned-in caption bar (captions change per word-chunk, so each chunk is
its own frame — no ffmpeg subtitle filters needed).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080

BG_TOP = (11, 16, 32)        # near-black navy
BG_BOTTOM = (30, 27, 75)     # deep indigo
ACCENT = (56, 189, 248)      # sky blue
TEXT_MAIN = (248, 250, 252)
TEXT_SOFT = (203, 213, 225)
CAPTION_BG = (2, 6, 23, 190)

_FONT_DIRS = [
    Path("C:/Windows/Fonts"),
    Path("/usr/share/fonts/truetype/dejavu"),
    Path("/System/Library/Fonts"),
]

_CANDIDATES_BOLD = ["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"]
_CANDIDATES_REG = ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"]


@lru_cache(maxsize=64)
def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    names = _CANDIDATES_BOLD if bold else _CANDIDATES_REG
    for d in _FONT_DIRS:
        for n in names:
            p = d / n
            if p.exists():
                return ImageFont.truetype(str(p), size)
    return ImageFont.load_default(size)


def _gradient() -> Image.Image:
    img = Image.new("RGB", (W, H), BG_TOP)
    top = Image.new("RGB", (W, H), BG_TOP)
    bottom = Image.new("RGB", (W, H), BG_BOTTOM)
    mask = Image.linear_gradient("L").resize((W, H))  # 0 top -> 255 bottom
    img = Image.composite(bottom, top, mask)
    return img.convert("RGBA")


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    for para in str(text).split("\n"):
        words = para.split()
        if not words:
            continue
        line = words[0]
        for w in words[1:]:
            trial = f"{line} {w}"
            if draw.textlength(trial, font=font) <= max_width:
                line = trial
            else:
                lines.append(line)
                line = w
        lines.append(line)
    return lines


def _draw_centered(img: Image.Image, lines: list[str], y: int, font, fill,
                   line_gap: int = 1.18) -> int:
    draw = ImageDraw.Draw(img)
    lh = int(font.size * line_gap)
    for line in lines:
        w = draw.textlength(line, font=font)
        draw.text(((W - w) / 2, y), line, font=font, fill=fill)
        y += lh
    return y


def _caption_bar(img: Image.Image, caption: str) -> None:
    """Burned-in subtitle strip at the bottom of the frame."""
    draw = ImageDraw.Draw(img, "RGBA")
    font = _font(42, bold=False)
    lines = _wrap(draw, caption, font, W - 260)[:2]
    bar_h = 30 + len(lines) * 56
    draw.rectangle([(0, H - bar_h), (W, H)], fill=CAPTION_BG)
    y = H - bar_h + 14
    for line in lines:
        w = draw.textlength(line, font=font)
        draw.text(((W - w) / 2, y), line, font=font, fill=TEXT_MAIN)
        y += 56


def title_slide(title: str, hashtags: list[str], brand: str = "JARVIS X") -> Image.Image:
    img = _gradient()
    draw = ImageDraw.Draw(img)

    # brand line
    brand_font = _font(38, bold=True)
    bw = draw.textlength(brand, font=brand_font)
    draw.text(((W - bw) / 2, 90), brand, font=brand_font, fill=ACCENT)

    # accent rule under the brand
    draw.rectangle([(W / 2 - 90, 155), (W / 2 + 90, 162)], fill=ACCENT)

    # title (wrapped, centered)
    title_font = _font(92, bold=True)
    lines = _wrap(draw, title, title_font, W - 320)
    total_h = len(lines) * int(92 * 1.15)
    y = (H - total_h) / 2 - 40
    _draw_centered(img, lines, y, title_font, TEXT_MAIN, 1.15)

    # hashtags
    if hashtags:
        tag_text = "  ".join(f"#{t}" for t in hashtags[:6])
        tag_font = _font(40, bold=False)
        lines = _wrap(draw, tag_text, tag_font, W - 240)
        _draw_centered(img, lines, y + total_h + 60, tag_font, TEXT_SOFT, 1.3)
    return img


def scene_slide(heading: str, body: str, index: int, total: int,
                caption: str | None = None) -> Image.Image:
    img = _gradient()
    draw = ImageDraw.Draw(img)

    # scene counter, top-right
    counter = f"{index} / {total}"
    c_font = _font(36, bold=True)
    cw = draw.textlength(counter, font=c_font)
    draw.text((W - 120 - cw, 80), counter, font=c_font, fill=ACCENT)

    # accent bar left of the heading
    heading_font = _font(76, bold=True)
    lines = _wrap(draw, heading, heading_font, W - 360)
    heading_h = len(lines) * int(76 * 1.15)
    body_font = _font(48, bold=False)
    body_lines = _wrap(draw, body, body_font, W - 360) if body else []
    body_h = len(body_lines) * int(48 * 1.35)

    y = (H - heading_h - body_h) / 2 - 60
    draw.rectangle([(140, y + 8), (152, y + heading_h - 12)], fill=ACCENT)

    yy = _draw_centered_block(draw, lines, y, heading_font, TEXT_MAIN, 1.15)
    if body_lines:
        yy += 34
        _draw_centered_block(draw, body_lines, yy, body_font, TEXT_SOFT, 1.35)

    if caption:
        _caption_bar(img, caption)
    return img


def _draw_centered_block(draw: ImageDraw.ImageDraw, lines: list[str], y: float,
                         font, fill, line_gap: float) -> float:
    lh = int(font.size * line_gap)
    for line in lines:
        w = draw.textlength(line, font=font)
        draw.text(((W - w) / 2, y), line, font=font, fill=fill)
        y += lh
    return y


def save(img: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(path, "PNG")
