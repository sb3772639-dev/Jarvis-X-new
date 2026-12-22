"""Atomic sliding-window rate limiting with Redis and a local dev fallback.

Keys are scoped per route class: auth endpoints get a stricter budget so
credential stuffing is throttled without punishing normal API traffic.
"""
from __future__ import annotations

import time
import logging
import uuid
from collections import defaultdict, deque
from threading import Lock

from app.core.config import settings
from app.core.errors import AppError, RateLimited

logger = logging.getLogger("jarvis.ratelimit")

_lock = Lock()
_buckets: dict[str, deque[float]] = defaultdict(deque)
_redis_client = None
_redis_keys: dict[str, float] = {}
_redis_warned = False

_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local cutoff = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local ttl = tonumber(ARGV[5])
redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
if redis.call('ZCARD', key) >= limit then return 0 end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, ttl)
return 1
"""


def _get_redis():
    global _redis_client
    if not settings.redis_url:
        return None
    if _redis_client is None:
        import redis

        _redis_client = redis.Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=0.25,
            socket_timeout=0.25,
            health_check_interval=30,
        )
    return _redis_client


def _check_memory(key: str, limit: int, window_sec: int) -> None:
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


def check_limit(key: str, limit: int, window_sec: int = 60) -> None:
    """Raise RateLimited if `limit` hits occurred within the window."""
    global _redis_warned
    try:
        client = _get_redis()
        if client is None:
            if settings.is_prod:
                raise AppError(503, "Redis is required for production rate limiting.",
                               type_="rate-limiter-unavailable")
            _check_memory(key, limit, window_sec)
            return
        now = time.time()
        redis_key = f"jarvis:ratelimit:{key}"
        with _lock:
            for stale_key, expiry in list(_redis_keys.items()):
                if expiry <= now:
                    _redis_keys.pop(stale_key, None)
            _redis_keys[redis_key] = now + max(1, window_sec)
        allowed = client.eval(
            _SLIDING_WINDOW_LUA, 1, redis_key, now,
            now - window_sec, limit, f"{now}:{uuid.uuid4().hex}",
            max(1, window_sec * 1000),
        )
        if not allowed:
            raise RateLimited(
                f"Rate limit exceeded ({limit} requests / {window_sec}s). Try again shortly."
            )
    except RateLimited:
        raise
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001 — development remains usable without Redis
        if settings.is_prod:
            raise AppError(
                503, "Shared rate limiter is unavailable; request was not processed.",
                type_="rate-limiter-unavailable",
            ) from exc
        if not _redis_warned:
            logger.warning("Redis rate limiter unavailable; using per-process limits: %s", exc)
            _redis_warned = True
        _check_memory(key, limit, window_sec)


def drop_redis_client() -> None:
    """Resume/recovery ke liye: stale client phenk do (§15).

    Sleep ke baad TCP session mar chuka hota hai — purana client har
    call par 0.25s timeout dega. Naya client agle check par khud ban jata
    hai (`_get_redis`). Keys ko chhuta nahi (sliding window zinda rehti).
    """
    global _redis_client
    client, _redis_client = _redis_client, None
    if client is not None:
        try:
            client.close()
        except Exception:  # noqa: BLE001 — best-effort cleanup
            pass


def reset() -> None:
    global _redis_warned
    with _lock:
        _buckets.clear()
        keys = list(_redis_keys)
        _redis_keys.clear()
        _redis_warned = False
    if keys and _redis_client is not None:
        try:
            _redis_client.delete(*keys)
        except Exception:  # noqa: BLE001 — reset is a dev/test helper
            pass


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
