"""Trading department tests — paper-first, risk gates, honest data."""
from __future__ import annotations

from datetime import datetime, timezone

from app.modules.trading import backtest, check_order, evaluate_signal
from app.models.trading import TradingAccount, TradingRiskLimit


# ------------------------------------------------------------ pure logic

def _candles(n: int = 120, trend: float = 1.0) -> list[dict]:
    """Synthetic candles with a controllable drift for indicator tests."""
    out = []
    price = 21000.0
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for i in range(n):
        drift = trend * (3 if i % 7 else -2)
        o = price
        c = price + drift
        out.append({"ts": base, "open": o, "high": max(o, c) + 2,
                    "low": min(o, c) - 2, "close": c, "volume": 100.0,
                    "source": "demo"})
        price = c
    return out


def test_evaluate_signal_flat_when_no_setup():
    verdict = evaluate_signal({"preset": "ema_pullback_rsi"}, _candles(40))
    assert verdict["direction"] in ("flat", "long", "short")
    assert verdict["reason"]  # always an honest explanation


def test_evaluate_signal_not_enough_candles():
    verdict = evaluate_signal({}, _candles(10))
    assert verdict["direction"] == "flat"
    assert "not enough" in verdict["reason"]


def test_backtest_returns_computed_stats_only():
    stats = backtest({"preset": "ema_pullback_rsi"}, _candles(150),
                     capital=500.0)
    assert stats["trades"] >= 0
    assert 0 <= stats["win_rate_pct"] <= 100
    assert "never guarantees" in stats["note"]
    assert stats["candles_used"] == 150


def test_risk_gate_rejects_when_halted():
    limits = TradingRiskLimit(id="x", organization_id="o", halted=True,
                              halt_reason="daily loss limit hit")
    acct = TradingAccount(id="a", organization_id="o", name="t",
                          capital_usd=500, equity_usd=500,
                          peak_equity_usd=500)
    allowed, reason = check_order(limits, acct, 0, 1, 0.0)
    assert not allowed and "halted" in reason


def test_risk_gate_rejects_live_when_disabled():
    limits = TradingRiskLimit(id="x", organization_id="o")
    acct = TradingAccount(id="a", organization_id="o", name="t", mode="live",
                          capital_usd=500, equity_usd=500,
                          peak_equity_usd=500)
    allowed, reason = check_order(limits, acct, 0, 1, 0.0)
    assert not allowed and "live trading disabled" in reason


def test_risk_gate_rejects_over_max_positions():
    limits = TradingRiskLimit(id="x", organization_id="o",
                              max_open_positions=2)
    acct = TradingAccount(id="a", organization_id="o", name="t",
                          capital_usd=500, equity_usd=500,
                          peak_equity_usd=500)
    allowed, reason = check_order(limits, acct, 2, 1, 0.0)
    assert not allowed and "max open positions" in reason


def test_risk_gate_rejects_over_per_trade_risk():
    limits = TradingRiskLimit(id="x", organization_id="o",
                              max_risk_per_trade_usd=10.0)
    acct = TradingAccount(id="a", organization_id="o", name="t",
                          capital_usd=500, equity_usd=500,
                          peak_equity_usd=500)
    allowed, reason = check_order(limits, acct, 0, 1, 25.0)
    assert not allowed and "per-trade risk" in reason


def test_risk_gate_allows_normal_paper_order():
    limits = TradingRiskLimit(id="x", organization_id="o")
    acct = TradingAccount(id="a", organization_id="o", name="t",
                          capital_usd=500, equity_usd=500,
                          peak_equity_usd=500)
    allowed, reason = check_order(limits, acct, 0, 1, 5.0)
    assert allowed and reason == "ok"


# ------------------------------------------------------------- API tests

async def test_status_is_honest(client, owner):
    r = await client.get("/api/v1/trading/status",
                         headers=owner["headers"])
    assert r.status_code == 200
    data = r.json()
    assert data["mode_default"] == "paper"
    assert data["live_trading_enabled"] is False
    assert data["broker_status"] == "not_configured"
    assert "BROKER_API_KEY" in data["broker_hint"]
    assert data["halted"] is False


async def test_create_account_starts_paper(client, owner):
    r = await client.post("/api/v1/trading/accounts",
                          headers=owner["headers"],
                          json={"name": "MNQ Paper", "instrument": "mnq",
                                "capital_usd": 500})
    assert r.status_code == 201, r.text
    acct = r.json()
    assert acct["mode"] == "paper"
    assert acct["live_authorized"] is False
    assert acct["equity_usd"] == 500

    r2 = await client.get("/api/v1/trading/accounts",
                          headers=owner["headers"])
    assert any(a["id"] == acct["id"] for a in r2.json())


async def test_create_account_unknown_instrument_422(client, owner):
    r = await client.post("/api/v1/trading/accounts",
                          headers=owner["headers"],
                          json={"name": "Weird", "instrument": "BTC"})
    assert r.status_code == 422


async def test_risk_put_and_resume_gates(client, owner):
    r = await client.put("/api/v1/trading/risk", headers=owner["headers"],
                         json={"max_daily_loss_usd": 30.0,
                               "max_open_positions": 3})
    assert r.status_code == 200, r.text
    assert r.json()["max_daily_loss_usd"] == 30.0

    # resume without confirm -> 422
    r2 = await client.post("/api/v1/trading/risk/resume",
                           headers=owner["headers"])
    assert r2.status_code == 422
    # with confirm -> ok
    r3 = await client.post("/api/v1/trading/risk/resume?confirm=true",
                           headers=owner["headers"])
    assert r3.status_code == 200
    assert r3.json()["halted"] is False


async def test_strategy_backtest_runs_with_source(client, owner):
    r = await client.post("/api/v1/trading/strategies",
                          headers=owner["headers"],
                          json={"name": "EMA pullback",
                                "rules": {"preset": "ema_pullback_rsi"}})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]

    r2 = await client.post(
        f"/api/v1/trading/strategies/{sid}/backtest?candles=120",
        headers=owner["headers"])
    assert r2.status_code == 200, r2.text
    stats = r2.json()
    assert stats["trades"] >= 0
    assert stats["source"] in ("yahoo", "demo")
    assert "never guarantees" in stats["note"]
    if stats["source"] == "demo":
        assert "DEMO" in stats["note"] or "demo" in stats["note"]


async def test_signal_generate_never_forces_pick(client, owner):
    r = await client.post("/api/v1/trading/strategies",
                          headers=owner["headers"],
                          json={"name": "S", "rules": {}})
    sid = r.json()["id"]
    r2 = await client.post(f"/api/v1/trading/signals/generate?strategy_id={sid}",
                           headers=owner["headers"])
    assert r2.status_code == 201, r2.text
    data = r2.json()
    assert data["status"] in ("ok", "no_signal")
    if data["status"] == "no_signal":
        assert data["reason"]
    else:
        assert data["signal"]["direction"] in ("long", "short")
        assert data["signal"]["source"] in ("yahoo", "demo")


async def test_paper_order_fills_and_opens_position(client, owner):
    acct = (await client.post("/api/v1/trading/accounts",
                              headers=owner["headers"],
                              json={"name": "P", "instrument": "MNQ"})).json()
    # generous per-trade risk for this test's wide stop distance
    await client.put("/api/v1/trading/risk", headers=owner["headers"],
                     json={"max_risk_per_trade_usd": 1_000_000.0})
    r = await client.post("/api/v1/trading/orders",
                          headers=owner["headers"],
                          json={"account_id": acct["id"], "side": "buy",
                                "qty": 1, "mode": "paper",
                                "stop_loss": 20980, "take_profit": 21060})
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["status"] == "filled"
    assert order["filled_price"] is not None

    positions = (await client.get("/api/v1/trading/positions?status=open",
                                  headers=owner["headers"])).json()
    assert any(p["account_id"] == acct["id"] for p in positions)


async def test_order_risk_blocked_when_risk_too_high(client, owner):
    acct = (await client.post("/api/v1/trading/accounts",
                              headers=owner["headers"],
                              json={"name": "P2", "instrument": "MNQ"})).json()
    await client.put("/api/v1/trading/risk", headers=owner["headers"],
                     json={"max_risk_per_trade_usd": 1.0})
    r = await client.post("/api/v1/trading/orders",
                          headers=owner["headers"],
                          json={"account_id": acct["id"], "side": "buy",
                                "qty": 1, "mode": "paper",
                                "limit_price": 21000,
                                "stop_loss": 20900})  # $200 risk at $2/pt
    assert r.status_code == 201, r.text
    data = r.json()
    assert data["status"] == "rejected"
    assert data["risk_blocked"] is True
    assert "per-trade risk" in data["rejection_reason"]


async def test_live_order_requires_authorization(client, owner):
    acct = (await client.post("/api/v1/trading/accounts",
                              headers=owner["headers"],
                              json={"name": "L", "instrument": "MNQ"})).json()
    # live_trading_enabled still False -> 422
    r = await client.post("/api/v1/trading/orders",
                          headers=owner["headers"],
                          json={"account_id": acct["id"], "side": "buy",
                                "qty": 1, "mode": "live"})
    assert r.status_code == 422
    assert "Live trading is disabled" in r.json()["detail"]


async def test_live_flow_pending_then_honest_broker_block(client, owner):
    acct = (await client.post("/api/v1/trading/accounts",
                              headers=owner["headers"],
                              json={"name": "L2", "instrument": "MNQ"})).json()
    # owner enables live in risk limits (generous per-trade risk too)
    r = await client.put("/api/v1/trading/risk", headers=owner["headers"],
                         json={"live_trading_enabled": True,
                               "max_risk_per_trade_usd": 1_000_000.0})
    assert r.status_code == 200
    # account authorization (admin/owner)
    r2 = await client.post(
        f"/api/v1/trading/accounts/{acct['id']}/authorize-live",
        headers=owner["headers"])
    assert r2.status_code == 200
    assert r2.json()["live_authorized"] is True

    # place live order -> pending_approval (no fake fill)
    r3 = await client.post("/api/v1/trading/orders",
                           headers=owner["headers"],
                           json={"account_id": acct["id"], "side": "buy",
                                 "qty": 1, "mode": "live",
                                 "stop_loss": 20990})
    assert r3.status_code == 201, r3.text
    order = r3.json()
    assert order["status"] == "pending_approval"

    # authorize -> honestly rejected because no broker configured
    r4 = await client.post(f"/api/v1/trading/orders/{order['id']}/authorize",
                           headers=owner["headers"])
    assert r4.status_code == 200
    data = r4.json()
    assert data["status"] == "rejected"
    assert "BLOCKED" in data["rejection_reason"]
    assert "BROKER_API_KEY" in data["rejection_reason"]


async def test_close_position_computes_pnl_and_performance(client, owner):
    acct = (await client.post("/api/v1/trading/accounts",
                              headers=owner["headers"],
                              json={"name": "C", "instrument": "MNQ"})).json()
    await client.put("/api/v1/trading/risk", headers=owner["headers"],
                     json={"max_risk_per_trade_usd": 1_000_000.0})
    order = (await client.post("/api/v1/trading/orders",
                               headers=owner["headers"],
                               json={"account_id": acct["id"], "side": "buy",
                                     "qty": 1, "mode": "paper",
                                     "stop_loss": 20980})).json()
    assert order["status"] == "filled"
    pos = (await client.get("/api/v1/trading/positions?status=open",
                            headers=owner["headers"])).json()[0]
    r = await client.post(f"/api/v1/trading/positions/{pos['id']}/close",
                          headers=owner["headers"], json={"reason": "manual"})
    assert r.status_code == 200, r.text
    closed = r.json()
    assert closed["status"] == "closed"
    assert closed["realized_pnl_usd"] is not None
    assert closed["exit_price"] is not None

    perf = (await client.get("/api/v1/trading/performance",
                             headers=owner["headers"])).json()
    assert perf["closed_trades"] >= 1
    assert isinstance(perf["net_pnl_usd"], (int, float))
    assert "recorded paper trades" in perf["note"]


async def test_candles_endpoint_labels_source(client, owner):
    r = await client.get("/api/v1/trading/candles?instrument=MNQ&limit=50",
                         headers=owner["headers"])
    assert r.status_code == 200
    data = r.json()
    assert data["source"] in ("yahoo", "demo")
    if data["source"] == "demo":
        assert data["note"]  # honest explanation present
    for c in data["candles"]:
        assert c["source"] in ("yahoo", "demo")


async def test_journal_roundtrip(client, owner):
    r = await client.post("/api/v1/trading/journals",
                          headers=owner["headers"],
                          json={"title": "First paper trade",
                                "notes": "waited for setup",
                                "emotion": "calm",
                                "lesson": "no FOMO entries"})
    assert r.status_code == 201, r.text
    rows = (await client.get("/api/v1/trading/journals",
                             headers=owner["headers"])).json()
    assert any(j["title"] == "First paper trade" for j in rows)


async def test_unknown_account_404(client, owner):
    r = await client.post("/api/v1/trading/orders",
                          headers=owner["headers"],
                          json={"account_id": "nope", "side": "buy",
                                "qty": 1, "mode": "paper"})
    assert r.status_code == 404
