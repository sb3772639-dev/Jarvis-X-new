"""Language detection for English / Urdu (script) / Roman Urdu.

Saath me **language safety net** bhi yahin hai: generated text usi zubaan
me honi chahiye jo mangi gayi. Chhote local models (qwen2.5:3b) aksar
Roman Urdu ki jagah Urdu/Arabic script ya English likh dete hain — wahi
checks + rewrite pass jo agent runs me chalta hai
(`orchestrator._answer_in_wrong_language` / `_rewrite_messages`) yahan
reused hote hain — ek hi jagah logic, kahin bhi duplicate nahi.
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# Urdu script range
_URDU_CHARS = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")

# High-signal Roman Urdu tokens (word-boundary matched).
# Only distinctive Urdu/Roman-Urdu words — common English words excluded.
_ROMAN_TOKENS = {
    "kya", "kia", "hai", "hain", "ho", "karo", "kerna", "karna", "kro",
    "mera", "meri", "mere", "tum", "aap", "nahi", "nhi", "nhe",
    "kaise", "kese", "kesay", "kaisay", "banao", "banado", "bana",
    "chahiye", "chaheye", "krna", "btao", "batado",
    "kaam", "kyun", "kyu", "kion", "wala", "wali",
    "mein", "aur", "ya", "yeh", "woh", "sab", "kuch", "bahut", "bohot",
    "jaldi", "shukriya", "salam", "assalam", "bhai", "karke",
    "raha", "rahi", "hoga", "hogi", "kr", "kiya", "liye", "liya",
    "abhi", "phir", "bhejo", "kholo", "chutti", "paisa", "tahqeeq",
    "batao", "batana", "ki", "ka", "ke", "ko", "hua", "hue", "huwa",
}

# Words so distinctive that even a single one marks Roman Urdu
_DISTINCTIVE = {
    "kya", "kia", "karo", "kerna", "karna", "kro", "mera", "meri", "mere",
    "nahi", "nhi", "kaise", "kese", "kesay", "kaisay", "banao", "banado",
    "chahiye", "chaheye", "krna", "btao", "batado", "kyun", "kyu", "kion",
    "wala", "wali", "raha", "rahi", "hoga", "hogi", "kiya", "liye", "liya",
    "karke", "assalam", "shukriya", "bhejo", "kholo", "chutti",
}


def detect_language(text: str) -> str:
    """Return 'ur' (Urdu script), 'roman_ur', or 'en'."""
    if not text or not text.strip():
        return "en"

    urdu_chars = len(_URDU_CHARS.findall(text))
    letters = sum(1 for c in text if c.isalpha())
    if letters and urdu_chars / max(letters, 1) > 0.30:
        return "ur"

    tokens = re.findall(r"[A-Za-z']+", text.lower())
    if tokens:
        hits = [t for t in tokens if t in _ROMAN_TOKENS]
        # ≥2 Urdu markers → Roman Urdu; or a single very-distinctive word
        # in a very short message (e.g. "btao", "kya hua").
        if len(hits) >= 2:
            return "roman_ur"
        if len(hits) == 1 and len(tokens) <= 2 and hits[0] in _DISTINCTIVE:
            return "roman_ur"
    return "en"

def locale_label(locale: str) -> str:
    return {
        "en": "English",
        "ur": "اردو",
        "roman_ur": "Roman Urdu",
    }.get(locale, locale)


# ------------------------------------------------------- safety net (gen)

def needs_language_fix(text: str, language: str) -> bool:
    """True = text requested zubaan me nahi hai (rewrite/fallback zaroori)."""
    if not text or language not in ("roman_ur", "ur", "en"):
        return False
    # Lazy import — orchestrator heavy hai aur social/outreach se circular
    # ho sakta hai; call time par app fully loaded hota hai.
    from app.modules.agents.orchestrator import (
        _answer_in_wrong_language,
        _has_urdu_script,
    )

    if language == "en":
        # English me Urdu/Arabic script = galat (Persian bhi U+0600 range me).
        return _has_urdu_script(text)
    return _answer_in_wrong_language(text, language)


async def ensure_language(text: str, language: str, *,
                          max_tokens: int = 400) -> str | None:
    """Text ko requested zubaan me rewrite karo; None = fix nahi ho saka.

    Caller decides: None par template fallback ya original — yahan kabhi
    fake/partial text wapas nahi milta.
    """
    if language == "en":
        # _rewrite_messages sirf Roman Urdu/Urdu targets banata hai (uske
        # system prompts "ROMAN URDU" hardcode karte hain). English request
        # par Urdu script aaya to seedha None -> caller template fallback
        # use karega (jo proper English hai) — Roman Urdu wapas likhwana
        # yahan galat hoga.
        return None

    from app.modules.agents.orchestrator import (
        _answer_in_wrong_language,
        _language_target,
        _rewrite_messages,
    )
    from app.modules.ai.providers import complete_with_fallback

    label, _ = _language_target(language)
    try:
        fix = await complete_with_fallback(
            _rewrite_messages(text, label, language),
            temperature=0.0, max_tokens=max_tokens, timeout=120.0,
        )
        out = (fix.text or "").strip()
        logger.info("language rewrite (%s, %s): %r", language, fix.model,
                    out[:300])
        if not out or fix.fallback:
            return None
        if not _answer_in_wrong_language(out, language):
            return out
    except Exception as exc:  # noqa: BLE001 — fix fail = original/fallback
        logger.warning("language rewrite failed: %s", exc)
    return None
