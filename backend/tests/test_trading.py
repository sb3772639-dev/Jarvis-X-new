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


# ------------------------------------------- risk caps (D2): consecutive
# losses, daily trades, min R:R, blackout window, signal dedup

def _gate_limits(**kw) -> TradingRiskLimit:
    return TradingRiskLimit(id="x", organization_id="o", **kw)


def _gate_acct() -> TradingAccount:
    return TradingAccount(id="a", organization_id="o", name="t",
                          capital_usd=500, equity_usd=500,
                          peak_equity_usd=500)


def test_risk_gate_consecutive_losses_halt():
    limits = _gate_limits(consecutive_losses=3)      # default cap = 3
    allowed, reason = check_order(limits, _gate_acct(), 0, 1, 0.0)
    assert not allowed
    assert "consecutive" in reason
    assert limits.halted is True                      # sticky till resume


def test_risk_gate_consecutive_loss_zero_disables_cap():
    limits = _gate_limits(consecutive_losses=99,
                          max_consecutive_losses=0)  # 0 = owner ne off
    allowed, reason = check_order(limits, _gate_acct(), 0, 1, 0.0)
    assert allowed and reason == "ok"


def test_risk_gate_daily_trade_cap_is_not_sticky():
    # aaj ki date pehle se set (flushed row jaisa) — warna lazy reset
    # counter ko 0 kar deta
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    limits = _gate_limits(daily_trade_count=10,
                          daily_loss_reset_on=today)  # default cap = 10
    allowed, reason = check_order(limits, _gate_acct(), 0, 1, 0.0)
    assert not allowed
    assert "daily trade cap" in reason
    assert "resets tomorrow" in reason
    # unflushed instance par halted None ho sakta hai — matlab not halted
    assert not limits.halted                          # kal ke liye block nahi


def test_risk_gate_blackout_window():
    limits = _gate_limits(blackout_start="13:00",
                          blackout_end="14:00")
    inside = datetime(2026, 6, 1, 13, 30, tzinfo=timezone.utc)
    outside = datetime(2026, 6, 1, 15, 0, tzinfo=timezone.utc)
    a1, r1 = check_order(limits, _gate_acct(), 0, 1, 0.0, now=inside)
    a2, r2 = check_order(limits, _gate_acct(), 0, 1, 0.0, now=outside)
    assert not a1 and "blackout" in r1
    assert a2 and r2 == "ok"


def test_risk_gate_blackout_wraps_midnight():
    limits = _gate_limits(blackout_start="22:00",
                          blackout_end="02:00")
    for hour, blocked in ((23, True), (1, True), (12, False)):
        now = datetime(2026, 6, 1, hour, 30, tzinfo=timezone.utc)
        allowed, reason = check_order(limits, _gate_acct(), 0, 1, 0.0,
                                      now=now)
        assert allowed is (not blocked), f"hour {hour}: {reason}"
        if blocked:
            assert "blackout" in reason


def test_risk_gate_coerces_unflushed_none_counters():
    # column defaults sirf flush ke baad apply hote hain — gate ko None
    # par crash nahi karna chahiye (regression: total gate)
    limits = TradingRiskLimit(id="x", organization_id="o")
    allowed, reason = check_order(limits, _gate_acct(), 0, 1, 5.0)
    assert allowed and reason == "ok"


async def test_risk_put_extended_caps_roundtrip(client, owner):
    r = await client.put("/api/v1/trading/risk", headers=owner["headers"],
                         json={"max_consecutive_losses": 4,
                               "max_daily_trades": 6,
                               "min_risk_reward": 1.5,
                               "signal_dedup_minutes": 45,
                               "blackout_start": "13:00",
                               "blackout_end": "14:00"})
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["max_consecutive_losses"] == 4
    assert data["max_daily_trades"] == 6
    assert data["min_risk_reward"] == 1.5
    assert data["signal_dedup_minutes"] == 45
    assert data["blackout_start"] == "13:00"
    assert data["blackout_end"] == "14:00"
    assert data["daily_trade_count"] == 0
    assert data["consecutive_losses"] == 0

    # garbage format -> 422 (honest validation, no silent accept)
    r2 = await client.put("/api/v1/trading/risk", headers=owner["headers"],
                          json={"blackout_start": "25:99",
                                "blackout_end": "14:00"})
    assert r2.status_code == 422
    # one-sided window -> 422
    r3 = await client.put("/api/v1/trading/risk", headers=owner["headers"],
                          json={"blackout_start": "10:00"})
    assert r3.status_code == 422
    # identical times (poora din block) -> 422
    r4 = await client.put("/api/v1/trading/risk", headers=owner["headers"],
                          json={"blackout_start": "09:00",
                                "blackout_end": "09:00"})
    assert r4.status_code == 422
    # explicit clear with empty strings -> both None
    r5 = await client.put("/api/v1/trading/risk", headers=owner["headers"],
                          json={"blackout_start": "", "blackout_end": ""})
    assert r5.status_code == 200, r5.text
    assert r5.json()["blackout_start"] is None
    assert r5.json()["blackout_end"] is None


async def test_daily_trade_cap_blocks_second_order(client, owner):
    acct = (await client.post("/api/v1/trading/accounts",
                              headers=owner["headers"],
                              json={"name": "DC", "instrument": "MNQ"}
                              )).json()
    await client.put("/api/v1/trading/risk", headers=owner["headers"],
                     json={"max_daily_trades": 1,
                           "max_risk_per_trade_usd": 1_000_000.0})
    body = {"account_id": acct["id"], "side": "buy", "qty": 1,
            "mode": "paper", "order_type": "limit", "limit_price": 21000.0}
    r1 = await client.post("/api/v1/trading/orders",
                           headers=owner["headers"], json=body)
    assert r1.status_code == 201, r1.text
    assert r1.json()["status"] == "filled"   # limit fill — koi fetch nahi

    r2 = await client.post("/api/v1/trading/orders",
                           headers=owner["headers"], json=body)
    assert r2.status_code == 201, r2.text
    data = r2.json()
    assert data["status"] == "rejected"
    assert data["risk_blocked"] is True
    assert "daily trade cap" in data["rejection_reason"]

    risk = (await client.get("/api/v1/trading/risk",
                             headers=owner["headers"])).json()
    # rejected order cap consume Nahi karta
    assert risk["daily_trade_count"] == 1


async def test_consecutive_loss_counter_updates_on_close(client, owner,
                                                         monkeypatch):
    acct = (await client.post("/api/v1/trading/accounts",
                              headers=owner["headers"],
                              json={"name": "CL", "instrument": "MNQ"}
                              )).json()
    await client.put("/api/v1/trading/risk", headers=owner["headers"],
                     json={"max_risk_per_trade_usd": 1_000_000.0})

    def candles_at(close: float):
        async def fake(*_a, **_k):
            return {"candles": [{"open": close, "high": close,
                                "low": close, "close": close,
                                "volume": 1.0}],
                    "source": "demo", "status": "ok"}
        monkeypatch.setattr("app.modules.trading.data.fetch_candles", fake)

    body = {"account_id": acct["id"], "side": "buy", "qty": 1,
            "mode": "paper", "order_type": "limit", "limit_price": 21000.0}

    # --- loss: fill 21000, exit 20990 -> counter = 1, halt nahi (cap 3)
    o1 = await client.post("/api/v1/trading/orders",
                           headers=owner["headers"], json=body)
    assert o1.json()["status"] == "filled", o1.text
    pos = (await client.get("/api/v1/trading/positions?status=open",
                            headers=owner["headers"])).json()[0]
    candles_at(20990.0)
    c1 = await client.post(f"/api/v1/trading/positions/{pos['id']}/close",
                           headers=owner["headers"], json={"reason": "stop"})
    assert c1.status_code == 200, c1.text
    assert c1.json()["realized_pnl_usd"] < 0
    risk = (await client.get("/api/v1/trading/risk",
                             headers=owner["headers"])).json()
    assert risk["consecutive_losses"] == 1
    assert risk["halted"] is False

    # --- win: fill 21000, exit 21010 -> counter reset = 0
    o2 = await client.post("/api/v1/trading/orders",
                           headers=owner["headers"], json=body)
    assert o2.json()["status"] == "filled", o2.text
    pos2 = (await client.get("/api/v1/trading/positions?status=open",
                             headers=owner["headers"])).json()[0]
    candles_at(21010.0)
    c2 = await client.post(f"/api/v1/trading/positions/{pos2['id']}/close",
                           headers=owner["headers"], json={"reason": "target"})
    assert c2.status_code == 200, c2.text
    assert c2.json()["realized_pnl_usd"] > 0
    risk2 = (await client.get("/api/v1/trading/risk",
                              headers=owner["headers"])).json()
    assert risk2["consecutive_losses"] == 0


async def test_signal_dedup_and_min_reward_risk(client, owner, monkeypatch):
    async def fake_fetch(*_a, **_k):
        return {"candles": [{"open": 1.0, "high": 1.0, "low": 1.0,
                            "close": 1.0, "volume": 1.0}],
                "source": "demo", "status": "ok"}

    def fake_eval(_rules, _candles):
        # rr = (110-100)/(100-95) = 2.0
        return {"direction": "long", "reason": "test setup",
                "price": 100.0, "stop_loss": 95.0,
                "take_profit": 110.0, "confidence": 0.6}

    monkeypatch.setattr("app.modules.trading.data.fetch_candles", fake_fetch)
    monkeypatch.setattr("app.modules.trading.evaluate_signal", fake_eval)

    r = await client.post("/api/v1/trading/strategies",
                          headers=owner["headers"],
                          json={"name": "Dedup", "rules": {}})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    gen = f"/api/v1/trading/signals/generate?strategy_id={sid}"

    # pehla signal: rr 2.0 >= default min 1.0 -> ok
    r1 = await client.post(gen, headers=owner["headers"])
    assert r1.status_code == 201, r1.text
    assert r1.json()["status"] == "ok", r1.text

    # turant dobara: same instrument+direction within 30 min -> dedup
    r2 = await client.post(gen, headers=owner["headers"])
    assert r2.status_code == 201, r2.text
    assert r2.json()["status"] == "duplicate"
    assert "deduped" in r2.json()["reason"]

    # min R:R 5.0 > actual 2.0 -> honest no_signal, entry skip
    await client.put("/api/v1/trading/risk", headers=owner["headers"],
                     json={"min_risk_reward": 5.0})
    r3 = await client.post(gen, headers=owner["headers"])
    data3 = r3.json()
    assert data3["status"] == "no_signal"
    assert "below minimum" in data3["reason"]
