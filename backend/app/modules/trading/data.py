"""Market data — real free Yahoo Finance data when reachable, otherwise
clearly-labeled DEMO candles. Never pass demo off as real: every candle
and every derived signal carries `source` (yahoo | demo).

MNQ (micro E-mini Nasdaq-100) tracks NQ=F, so Yahoo's NQ=F series is used
as the free proxy. Point value for risk math: MNQ = $2/point.
"""
from __future__ import annotations

import logging
import math
import random
from datetime import datetime, timedelta, timezone

import httpx

logger = logging.getLogger(__name__)

# instrument -> (yahoo symbol, $ per index point)
INSTRUMENTS = {
    "MNQ": ("NQ=F", 2.0),
    "NQ": ("NQ=F", 20.0),
    "ES": ("ES=F", 50.0),
    "MES": ("ES=F", 5.0),
}

_YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
_HEADERS = {"User-Agent": "Mozilla/5.0 (JARVIS-X paper-trading)"}

# demo series state (per instrument/timeframe) — labeled demo forever
_DEMO_SEED: dict[str, dict] = {}


def point_value(instrument: str) -> float:
    return INSTRUMENTS.get(instrument, ("", 2.0))[1]


def _interval_seconds(timeframe: str) -> int:
    return {"1m": 60, "5m": 300, "15m": 900, "1h": 3600,
            "4h": 14400, "1d": 86400}.get(timeframe, 300)


def _demo_candles(instrument: str, timeframe: str, limit: int) -> list[dict]:
    """Seeded random-walk candles, source='demo' — practice data only."""
    key = f"{instrument}:{timeframe}"
    state = _DEMO_SEED.get(key)
    if state is None:
        base = {"MNQ": 21000.0, "NQ": 21000.0, "ES": 6000.0,
                "MES": 6000.0}.get(instrument, 100.0)
        state = {"price": base, "rng": random.Random(hash(key) & 0xFFFF)}
        _DEMO_SEED[key] = state

    rng: random.Random = state["rng"]
    step = _interval_seconds(timeframe)
    now = datetime.now(timezone.utc)
    out: list[dict] = []
    price = float(state["price"])
    for i in range(limit):
        ts = now - timedelta(seconds=step * (limit - i))
        drift = rng.gauss(0, price * 0.0006)
        o = price
        c = max(0.01, price + drift)
        h = max(o, c) + abs(rng.gauss(0, price * 0.0003))
        lo = min(o, c) - abs(rng.gauss(0, price * 0.0003))
        out.append({"ts": ts, "open": round(o, 2), "high": round(h, 2),
                    "low": round(lo, 2), "close": round(c, 2),
                    "volume": float(rng.randint(50, 5000)),
                    "source": "demo"})
        price = c
    state["price"] = price
    return out


async def fetch_candles(instrument: str, timeframe: str = "5m",
                        limit: int = 200) -> dict:
    """Candles for analysis.

    Returns {status: ok|demo, source: yahoo|demo, candles: [...], note?}
    - ok    : real market data from Yahoo (free, no key)
    - demo  : simulated practice data — ALWAYS labeled, never presented
              as real prices anywhere downstream.
    """
    sym = INSTRUMENTS.get(instrument, (None, None))[0]
    if not sym:
        return {"status": "demo", "source": "demo", "candles": [],
                "note": f"Unknown instrument {instrument}."}

    range_map = {"1m": "1d", "5m": "5d", "15m": "5d", "1h": "1mo",
                 "4h": "1mo", "1d": "1y"}
    try:
        async with httpx.AsyncClient(timeout=15, headers=_HEADERS) as client:
            r = await client.get(
                _YAHOO_URL.format(symbol=sym),
                params={"interval": timeframe if timeframe != "4h" else "1h",
                        "range": range_map.get(timeframe, "5d")})
        data = r.json()
        result = ((data.get("chart") or {}).get("result") or [None])[0]
        if r.status_code != 200 or not result:
            raise ValueError(str(data.get("chart", {}).get("error"))[:200])
        stamps = result["timestamp"] or []
        quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
        candles = []
        for i, ts in enumerate(stamps):
            o = (quote.get("open") or [None] * len(stamps))[i]
            h = (quote.get("high") or [None] * len(stamps))[i]
            lo = (quote.get("low") or [None] * len(stamps))[i]
            c = (quote.get("close") or [None] * len(stamps))[i]
            if None in (o, h, lo, c):
                continue
            candles.append({
                "ts": datetime.fromtimestamp(ts, tz=timezone.utc),
                "open": float(o), "high": float(h), "low": float(lo),
                "close": float(c),
                "volume": float((quote.get("volume") or
                                 [0] * len(stamps))[i] or 0),
                "source": "yahoo",
            })
        if len(candles) < 30:
            raise ValueError(f"only {len(candles)} candles")
        return {"status": "ok", "source": "yahoo",
                "candles": candles[-limit:]}
    except Exception as exc:  # noqa: BLE001 — any failure -> honest demo
        logger.warning("yahoo data failed (%s) — demo candles labeled demo",
                       exc)
        candles = _demo_candles(instrument, timeframe, limit)
        return {
            "status": "demo", "source": "demo", "candles": candles,
            "note": ("Live market data unavailable (Yahoo Finance unreachable"
                     f": {str(exc)[:120]}). Showing clearly-labeled DEMO "
                     "practice data — do not trade real decisions on it."),
        }
