"""System-sleep resume detection + recovery (spec §15).

Windows sleep/hibernate ke baad pooled DB connections aur Redis client
stale reh jate hain — user ne "backend wedged after sleep" (WinError 64
class) report kiya tha. Ye module event loop me ek halka watcher chalata
hai: apne wall-clock cadence se gap nikalta hai (sleep ke dauran timers
freeze hote hain, wake par gap dikhta hai), gap milte hi stale resources
reset karta hai — agle use par naye connections bante hain.

Idempotent; `clock`/`on_resume` injectable hain taake tests bina asli
system-sleep ke chalein. Recovery sirf connection-pool reset hai (data
ko chhuta nahi), isliye ek false-positive bhi safe hai.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

logger = logging.getLogger("jarvis.resume")

# 1s cadence; wall-clock gap 6s+ = sleep/resume ya event-loop freeze.
DEFAULT_INTERVAL_S = 1.0
DEFAULT_GAP_S = 5.0


async def recover_after_resume() -> None:
    """Stale pooled resources phenk do (agle use par naye connections)."""
    from app.core import ratelimit
    from app.core.database import engine

    ratelimit.drop_redis_client()
    await engine.dispose()
    logger.warning(
        "resume/freeze detected — DB pool disposed, Redis client reset")


async def resume_watcher(
    stop: asyncio.Event,
    *,
    interval: float = DEFAULT_INTERVAL_S,
    gap: float = DEFAULT_GAP_S,
    on_resume: Callable[[], Awaitable[None]] = recover_after_resume,
    clock: Callable[[], float] = time.time,
) -> None:
    """`stop` set hone tak cadence maintain karo; wall-clock gap = resume signal.

    Loop ke wait timers suspend ke dauran freeze hote hain, lekin
    `time.time()` (wall clock) poori neend ke baad aage badh chuka hota
    hai — pehla tick hi gap nikaal deta hai.
    """
    last = clock()
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
            return
        except TimeoutError:
            pass
        now = clock()
        elapsed = now - last
        last = now
        if elapsed >= interval + gap:
            logger.warning(
                "clock gap %.1fs (cadence %.1fs) — system resume/freeze",
                elapsed, interval)
            try:
                await on_resume()
            except Exception as exc:  # noqa: BLE001 — watcher ko zinda rakhna hai
                logger.error("resume recovery failed: %s", exc)
