"""Sliding-window rate limiting (in-memory; Redis-backed adapter for prod).

Keys are scoped per route class: auth endpoints get a stricter budget so
credential stuffing is throttled without punishing normal API traffic.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock

from app.core.config import settings
from app.core.errors import RateLimited

_lock = Lock()
_buckets: dict[str, deque[float]] = defaultdict(deque)


def check_limit(key: str, limit: int, window_sec: int = 60) -> None:
    """Raise RateLimited if `limit` hits occurred within the window."""
    now = time.monotonic()
    with _lock:
        bucket = _buckets[key]
        cutoff = now - window_sec
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            raise RateLimited(
                f"Rate limit exceeded ({limit} requests / {window_sec}s). Try again shortly."
            )
        bucket.append(now)


def reset() -> None:
    with _lock:
        _buckets.clear()


def client_key(request, scope: str) -> str:
    ip = request.client.host if request.client else "unknown"
    user = getattr(request.state, "user_id", None) or "-"
    return f"{scope}:{ip}:{user}"


def limit_auth(request) -> None:
    check_limit(
        client_key(request, "auth"),
        settings.auth_rate_limit_per_minute,
        60,
    )


def limit_api(request) -> None:
    check_limit(
        client_key(request, "api"),
        settings.rate_limit_per_minute,
        60,
    )
