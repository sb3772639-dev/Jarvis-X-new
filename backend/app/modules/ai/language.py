"""Language detection for English / Urdu (script) / Roman Urdu."""
from __future__ import annotations

import re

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
