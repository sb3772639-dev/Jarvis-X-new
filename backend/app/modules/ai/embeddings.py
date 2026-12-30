"""Optional semantic embeddings for long-term memory recall.

Uses Gemini's OpenAI-compatible ``/embeddings`` endpoint (same AI Studio
key as chat). Without a key — or on any transport/shape failure — callers
get ``None`` and recall degrades honestly to keyword matching. Never a
fake vector, never a hard failure of the memory feature itself.
"""
from __future__ import annotations

import json
import logging
import math

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

EMBED_TIMEOUT = 20.0


async def embed_texts(texts: list[str]) -> list[list[float]] | None:
    """Embed texts; ``None`` = embeddings unavailable (no key / failure)."""
    if not settings.gemini_api_key or not texts:
        return None
    payload = {
        "model": settings.gemini_embedding_model,
        "input": texts,
        "encoding_format": "float",
    }
    headers = {"Authorization": f"Bearer {settings.gemini_api_key}"}
    try:
        async with httpx.AsyncClient(timeout=EMBED_TIMEOUT) as client:
            r = await client.post(
                f"{settings.gemini_base_url}/embeddings",
                json=payload,
                headers=headers,
            )
            r.raise_for_status()
            data = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning(
            "embeddings unavailable (%s) — keyword recall fallback", exc
        )
        return None
    items = data.get("data") or []
    if len(items) != len(texts):
        logger.warning(
            "embeddings: expected %d vectors, got %d", len(texts), len(items)
        )
        return None
    vectors = [item.get("embedding") for item in items]
    if any(not isinstance(v, list) or not v for v in vectors):
        return None
    return vectors  # type: ignore[return-value]


def cosine(a: list[float], b: list[float]) -> float:
    """Cosine similarity in [-1, 1]; 0.0 on empty/shape-mismatched input."""
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def dump_embedding(v: list[float]) -> str:
    return json.dumps(v)


def load_embedding(raw: str | None) -> list[float] | None:
    if not raw:
        return None
    try:
        v = json.loads(raw)
    except ValueError:
        return None
    return v if isinstance(v, list) and v else None
