"""Video script generation — the LLM writes the whole video package.

One call produces: YouTube title, description, hashtags and the scene list
(heading + slide text + spoken narration). Works for en / roman_ur / ur.
"""
from __future__ import annotations

import json
import logging
import re

from app.modules.ai.providers import complete_with_fallback

logger = logging.getLogger(__name__)

LANG_INSTRUCTIONS = {
    "en": (
        "Write everything in clear, plain English."
    ),
    "roman_ur": (
        "Write the narration and slide text in ROMAN URDU (Urdu words in "
        "English letters, e.g. aapki, nahi, hai, mein, aur). Keep English "
        "business words (invoice, task, lead, video, YouTube) in English. "
        "Never use Urdu/Arabic script characters."
    ),
    "ur": (
        "Write the narration, slide text, title and description in Urdu "
        "(اردو رسم الخط)."
    ),
}

PROMPT = """You are a short-form video scriptwriter for a business YouTube channel.

TOPIC: {topic}
LANGUAGE: {lang_instruction}

Return ONLY a JSON object (no markdown, no commentary) with this exact shape:
{{
  "title": "YouTube title, max 95 characters, catchy, no hashtag symbols",
  "description": "2-3 short paragraphs for the YouTube description. End with a "
                 "line of hashtags as plain words. Write it in the same "
                 "language as the narration.",
  "hashtags": ["5 to 8 lowercase hashtags without the # symbol"],
  "scenes": [
    {{
      "heading": "short slide heading, max 40 characters",
      "text": "1-2 short bullet-style lines for the slide, max 110 characters",
      "narration": "what the voiceover says for this scene, 1-2 plain "
                   "sentences a non-technical person can follow"
    }}
  ]
}}

Rules:
- 5 scenes total: scene 1 is the hook/intro, scene 5 is the outro/CTA.
- Narration must add up to roughly 60-90 seconds of speech total.
- Never invent statistics, prices or numbers you are not sure about.
- The narration must match the slide text — never contradict it.
- Output the JSON object and nothing else.
"""


def _extract_json(raw: str) -> dict:
    """Pull the first JSON object out of a model reply (handles ``` fences)."""
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE)
    start = text.find("{")
    if start == -1:
        raise ValueError(f"no JSON object in model reply: {raw[:200]!r}")
    depth = 0
    for i in range(start, len(text)):
        if text[i] == "{":
            depth += 1
        elif text[i] == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise ValueError("unterminated JSON object in model reply")


def _validate(pkg: dict) -> dict:
    """Normalize + reject packages a render pass cannot use."""
    title = str(pkg.get("title") or "").strip()
    if not title:
        raise ValueError("script package has no title")
    scenes = pkg.get("scenes")
    if not isinstance(scenes, list) or len(scenes) < 3:
        raise ValueError("script package needs at least 3 scenes")
    clean = []
    for s in scenes:
        narration = str(s.get("narration") or "").strip()
        if not narration:
            continue
        clean.append({
            "heading": str(s.get("heading") or title)[:80].strip(),
            "text": str(s.get("text") or "").strip()[:220],
            "narration": narration,
        })
    if len(clean) < 3:
        raise ValueError("script package has fewer than 3 usable scenes")
    hashtags = pkg.get("hashtags") or []
    hashtags = [str(h).lstrip("#").strip().lower() for h in hashtags if str(h).strip()]
    return {
        "title": title[:100],
        "description": str(pkg.get("description") or "").strip()[:4800],
        "hashtags": hashtags[:8],
        "scenes": clean,
    }


async def generate_script(topic: str, language: str, provider: str | None = None) -> dict:
    """Ask the model for the full video package; raises on unusable output."""
    lang_instruction = LANG_INSTRUCTIONS.get(language, LANG_INSTRUCTIONS["en"])
    messages = [{"role": "user", "content": PROMPT.format(
        topic=topic[:500], lang_instruction=lang_instruction,
    )}]
    result = await complete_with_fallback(
        messages, provider=provider, temperature=0.6, max_tokens=1600,
        # CPU inference runs at ~4.4 tok/s here, so 1600 tokens legitimately
        # takes ~6 minutes — the default 120s chat budget cut it off mid-run.
        timeout=600.0,
    )
    if result.fallback or not (result.text or "").strip():
        raise ValueError(f"no script from provider ({result.provider})")
    pkg = _validate(_extract_json(result.text))
    logger.info("video script ok: %r, %d scenes", pkg["title"], len(pkg["scenes"]))
    return pkg
