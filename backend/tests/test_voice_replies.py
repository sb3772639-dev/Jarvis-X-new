"""Voice instant replies for the new trading/dropshipping tools.

These are the sub-second deterministic templates used when Jarvis can
answer from one cached/safe tool result without an LLM round-trip.
"""
from __future__ import annotations

from app.modules.agents.orchestrator import _voice_instant_reply


def test_trading_status_instant_reply_en_and_roman_urdu():
    steps = [{
        "tool": "trading_status",
        "status": "ok",
        "result": {
            "halted": False,
            "accounts": [{"name": "Paper", "equity_usd": 10000.0}],
            "open_positions": 2,
            "closed_trades": 5,
            "daily_pnl_usd": 120.5,
            "last_signal": {"direction": "long", "price": 20500.25,
                            "source": "yahoo"},
        },
    }]
    en = _voice_instant_reply(steps, "en")
    ur = _voice_instant_reply(steps, "roman_ur")
    assert en and "paper mode" in en.lower()
    assert "10000.00 dollars" in en
    assert "long at 20500.25 (yahoo)" in en
    assert ur and "paper mode" in ur
    assert "dollar" in ur
    # non-halted status must not scream HALTED
    assert "HALTED" not in (en or "")


def test_trading_halt_is_announced():
    steps = [{
        "tool": "trading_status", "status": "ok",
        "result": {"halted": True, "halt_reason": "daily loss limit",
                   "accounts": [], "open_positions": 0,
                   "closed_trades": 0, "daily_pnl_usd": -500.0},
    }]
    en = _voice_instant_reply(steps, "en")
    assert en and "HALTED" in en and "daily loss limit" in en


def test_dropship_status_instant_reply():
    steps = [{
        "tool": "dropship_status", "status": "ok",
        "result": {"products": 4, "suppliers": 2, "orders_open": 1,
                   "shopify": "not_configured"},
    }]
    en = _voice_instant_reply(steps, "en")
    ur = _voice_instant_reply(steps, "roman_ur")
    assert en and "4 products" in en and "Shopify not configured" in en
    assert ur and "1 open orders" in ur


def test_no_reply_for_multistep_or_error():
    ok = _voice_instant_reply([], "en")
    assert ok is None
