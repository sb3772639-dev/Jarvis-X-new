"""Trading department engine — paper-first, risk-gated, honest data.

Flow (spec §9):
  candles (yahoo|demo) -> strategy rules -> signal -> risk engine check
  -> paper fill (simulated broker) -> position -> journal/performance.

Safety encoded here:
- live orders impossible unless risk.live_trading_enabled AND
  account.live_authorized (checked in API + here).
- risk engine halts new orders when daily loss / drawdown / max open
  positions are hit; halt is sticky until owner clears it.
- no fabricated prices: signals store `source` from the candles.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.trading import (
    MarketCandle,
    TradingAccount,
    TradingOrder,
    TradingPosition,
    TradingRiskLimit,
    TradingSignal,
    TradingStrategy,
)
from app.modules.trading import data as market

logger = logging.getLogger(__name__)


def _id() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------- strategy

def _ema(values: list[float], period: int) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    k = 2.0 / (period + 1)
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    prev = seed
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def _rsi(values: list[float], period: int = 14) -> list[float | None]:
    out: list[float | None] = [None] * len(values)
    if len(values) <= period:
        return out
    gains = losses = 0.0
    for i in range(1, period + 1):
        d = values[i] - values[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    avg_g, avg_l = gains / period, losses / period
    out[period] = 100.0 if avg_l == 0 else 100 - 100 / (1 + avg_g / avg_l)
    for i in range(period + 1, len(values)):
        d = values[i] - values[i - 1]
        avg_g = (avg_g * (period - 1) + max(d, 0)) / period
        avg_l = (avg_l * (period - 1) + max(-d, 0)) / period
        out[i] = 100.0 if avg_l == 0 else 100 - 100 / (1 + avg_g / avg_l)
    return out


def evaluate_signal(rules: dict, candles: list[dict]) -> dict:
    """Evaluate strategy rules on candles -> {direction, reason, stop, tp}.

    Preset 'ema_pullback_rsi': long when fast EMA > slow EMA and RSI
    pulled back below 45 then turns up; short is the mirror.
    Returns direction='flat' when nothing qualifies — never force a signal.
    """
    if len(candles) < 30:
        return {"direction": "flat", "reason": "not enough candles"}
    closes = [c["close"] for c in candles]
    preset = rules.get("preset", "ema_pullback_rsi")
    fast_p = int(rules.get("fast", 9))
    slow_p = int(rules.get("slow", 21))
    rsi_lo = float(rules.get("rsi_oversold", 45))
    rsi_hi = float(rules.get("rsi_overbought", 55))
    atr_mult = float(rules.get("stop_atr_mult", 1.5))
    rr = float(rules.get("risk_reward", 2.0))

    fast = _ema(closes, fast_p)
    slow = _ema(closes, slow_p)
    rsi = _rsi(closes, 14)
    if fast[-1] is None or slow[-1] is None or rsi[-1] is None:
        return {"direction": "flat", "reason": "indicators warming up"}

    # ATR approximation from candle highs/lows
    trs = []
    for c in candles[-14:]:
        trs.append(max(c["high"] - c["low"],
                       abs(c["high"] - candles[0]["close"]),
                       abs(c["low"] - candles[0]["close"])))
    atr = sum(trs) / len(trs) or closes[-1] * 0.001

    price = closes[-1]
    r_prev = rsi[-2] if rsi[-2] is not None else 50.0

    if preset == "ema_pullback_rsi":
        if fast[-1] > slow[-1] and r_prev < rsi_lo <= rsi[-1]:
            direction, reason = "long", (
                f"fast EMA {fast[-1]:.0f} > slow EMA {slow[-1]:.0f}, RSI "
                f"turning up from {r_prev:.0f}")
        elif fast[-1] < slow[-1] and r_prev > rsi_hi >= rsi[-1]:
            direction, reason = "short", (
                f"fast EMA {fast[-1]:.0f} < slow EMA {slow[-1]:.0f}, RSI "
                f"turning down from {r_prev:.0f}")
        else:
            return {"direction": "flat",
                    "reason": "no setup (trend/RSI conditions not met)"}
    else:
        return {"direction": "flat", "reason": f"unknown preset {preset}"}

    if direction == "long":
        stop = price - atr * atr_mult
        tp = price + atr * atr_mult * rr
    else:
        stop = price + atr * atr_mult
        tp = price - atr * atr_mult * rr
    return {"direction": direction, "reason": reason,
            "price": price, "stop_loss": round(stop, 2),
            "take_profit": round(tp, 2), "confidence": 0.6}


async def _default_instrument(db: AsyncSession, org_id: str) -> str:
    """Org's default account instrument (first active account, else MNQ)."""
    acct = (await db.execute(
        select(TradingAccount).where(
            TradingAccount.organization_id == org_id,
            TradingAccount.status == "active",
        ).order_by(TradingAccount.created_at.asc()).limit(1)
    )).scalar_one_or_none()
    return acct.instrument if acct else "MNQ"


async def generate_signal(db: AsyncSession, org_id: str,
                          strategy: TradingStrategy) -> dict:
    """Fetch candles, evaluate strategy, persist + return a TradingSignal."""
    instrument = await _default_instrument(db, org_id)
    data = await market.fetch_candles(instrument, strategy.timeframe)
    verdict = evaluate_signal(strategy.rules or {}, data["candles"])
    if verdict["direction"] == "flat":
        return {"status": "no_signal", "reason": verdict["reason"],
                "source": data["source"], "data_status": data["status"]}

    limits = await get_or_create_limits(db, org_id)

    # min reward:risk — entry uske neeche kabhi nahi; 0 = off
    min_rr = (limits.min_risk_reward
              if limits.min_risk_reward is not None else 1.0)
    price = verdict["price"]
    stop = verdict.get("stop_loss")
    tp = verdict.get("take_profit")
    if min_rr > 0 and stop is not None and tp is not None:
        dist = abs(price - stop)
        rr = (abs(tp - price) / dist) if dist > 0 else 0.0
        if rr < min_rr:
            return {"status": "no_signal",
                    "reason": (f"reward:risk {rr:.2f} below minimum "
                               f"{min_rr:.2f} — entry skipped"),
                    "source": data["source"],
                    "data_status": data["status"]}

    # duplicate-signal dedup — same instrument+direction within window
    dedup_min = (limits.signal_dedup_minutes
                 if limits.signal_dedup_minutes is not None else 30)
    if dedup_min > 0:
        # SQLite func.now() naive UTC stored karta hai -> naive cutoff
        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - \
            timedelta(minutes=dedup_min)
        recent = (await db.execute(
            select(TradingSignal).where(
                TradingSignal.organization_id == org_id,
                TradingSignal.instrument == instrument,
                TradingSignal.direction == verdict["direction"],
                TradingSignal.created_at >= cutoff,
            ).order_by(TradingSignal.created_at.desc()).limit(1)
        )).scalar_one_or_none()
        if recent is not None:
            return {"status": "duplicate",
                    "reason": (f"same {verdict['direction']} signal for "
                               f"{instrument} already generated within "
                               f"{dedup_min} min — deduped"),
                    "source": data["source"],
                    "data_status": data["status"]}

    sig = TradingSignal(
        id=_id(), organization_id=org_id, strategy_id=strategy.id,
        instrument=instrument, timeframe=strategy.timeframe,
        direction=verdict["direction"], price=verdict["price"],
        stop_loss=verdict["stop_loss"], take_profit=verdict["take_profit"],
        confidence=verdict.get("confidence", 0.5), reason=verdict["reason"],
        source=data["source"], status="new",
    )
    db.add(sig)
    await db.commit()
    await db.refresh(sig)
    return {"status": "ok", "signal": sig, "source": data["source"],
            "data_status": data["status"], "note": data.get("note")}


# ---------------------------------------------------------------- risk

async def get_or_create_limits(db: AsyncSession,
                               org_id: str) -> TradingRiskLimit:
    row = (await db.execute(select(TradingRiskLimit).where(
        TradingRiskLimit.organization_id == org_id))).scalar_one_or_none()
    if row is None:
        row = TradingRiskLimit(id=_id(), organization_id=org_id)
        db.add(row)
        await db.commit()
        await db.refresh(row)
    return row


def _reset_daily_if_needed(limits: TradingRiskLimit) -> None:
    today = _now().strftime("%Y-%m-%d")
    if limits.daily_loss_reset_on != today:
        limits.daily_realized_pnl_usd = 0.0
        limits.daily_trade_count = 0
        limits.daily_loss_reset_on = today


def _in_blackout(start: str, end: str, now: datetime) -> bool:
    """True jab `now` (UTC) blackout window ke andar ho.

    HH:MM string comparison zero-padded form me safe hai. Window
    midnight wrap kar sakta hai (22:00->02:00 = raat ka window).
    """
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    cur = now.astimezone(timezone.utc).strftime("%H:%M")
    if start < end:
        return start <= cur < end
    return cur >= start or cur < end   # wrap-around window


def check_order(limits: TradingRiskLimit, account: TradingAccount,
                open_positions: int, qty: int,
                risk_usd: float,
                now: datetime | None = None) -> tuple[bool, str]:
    """Pure risk gate. Returns (allowed, honest_reason).

    Column defaults only apply after a DB flush, so every limit is
    coerced here (None -> model default) to keep the gate total.
    Date-scoped counters reset lazily on first check of a new day.
    """
    _reset_daily_if_needed(limits)
    max_open = limits.max_open_positions or 2
    max_daily = (limits.max_daily_loss_usd
                 if limits.max_daily_loss_usd is not None else 25.0)
    max_dd = (limits.max_drawdown_pct
              if limits.max_drawdown_pct is not None else 10.0)
    max_risk = (limits.max_risk_per_trade_usd
                if limits.max_risk_per_trade_usd is not None else 10.0)
    max_consec = (limits.max_consecutive_losses
                  if limits.max_consecutive_losses is not None else 3)
    max_trades = (limits.max_daily_trades
                  if limits.max_daily_trades is not None else 10)
    daily_pnl = limits.daily_realized_pnl_usd or 0.0
    consec = limits.consecutive_losses or 0
    trades_today = limits.daily_trade_count or 0

    if limits.halted:
        return False, f"halted: {limits.halt_reason or 'risk halt active'}"
    if not limits.live_trading_enabled and account.mode == "live":
        return False, "live trading disabled in risk limits (paper only)"
    if account.mode == "live" and not account.live_authorized:
        return False, "live mode not authorized for this account"
    if open_positions + qty > max_open:
        return False, (f"max open positions {max_open} "
                       f"reached ({open_positions} open)")
    if daily_pnl <= -max_daily:
        limits.halted = True
        limits.halt_reason = (f"daily loss limit ${max_daily}"
                              f" hit (PnL {daily_pnl:.2f})")
        return False, limits.halt_reason
    if account.peak_equity_usd and account.equity_usd is not None:
        dd = (account.peak_equity_usd - account.equity_usd) / \
            account.peak_equity_usd * 100
        if dd >= max_dd:
            limits.halted = True
            limits.halt_reason = (f"drawdown {dd:.1f}% >= limit "
                                  f"{max_dd}%")
            return False, limits.halt_reason
    # consecutive losses -> sticky halt (owner resume karta hai); 0 = off
    if max_consec > 0 and consec >= max_consec:
        limits.halted = True
        limits.halt_reason = (f"{consec} consecutive losses >= limit "
                              f"{max_consec}")
        return False, limits.halt_reason
    # daily trade cap -> sirf aaj ke liye, kal reset (sticky nahi); 0 = off
    if max_trades > 0 and trades_today >= max_trades:
        return False, (f"daily trade cap {max_trades} reached "
                       f"({trades_today} today) — resets tomorrow")
    # blackout window (optional, HH:MM UTC) -> no new orders
    if limits.blackout_start and limits.blackout_end:
        ref = now if now is not None else _now()
        if _in_blackout(limits.blackout_start, limits.blackout_end, ref):
            return False, (f"blackout window {limits.blackout_start}-"
                           f"{limits.blackout_end} UTC active — no new "
                           f"orders")
    if risk_usd > max_risk:
        return False, (f"per-trade risk ${risk_usd:.2f} exceeds limit "
                       f"${max_risk}")
    return True, "ok"


# ------------------------------------------------------------- paper fill

async def paper_execute(db: AsyncSession, org_id: str,
                        order: TradingOrder) -> TradingOrder:
    """Simulated broker: fills market orders at signal/last price.

    Sets status='filled', opens a TradingPosition, updates account equity.
    This is PAPER only — live goes through approval flow in the API.
    """
    price = order.limit_price or order.stop_price
    if price is None:
        sig = None
        if order.signal_id:
            sig = (await db.execute(select(TradingSignal).where(
                TradingSignal.id == order.signal_id))).scalar_one_or_none()
        price = sig.price if sig else None
    if price is None:
        data = await market.fetch_candles(order.instrument, "5m", 2)
        price = data["candles"][-1]["close"] if data["candles"] else None
    if price is None:
        order.status = "rejected"
        order.rejection_reason = "no price available for paper fill"
        return order

    order.status = "filled"
    order.filled_price = float(price)
    order.filled_at = _now()
    side = "long" if order.side == "buy" else "short"
    pos = TradingPosition(
        id=_id(), organization_id=org_id, account_id=order.account_id,
        instrument=order.instrument, side=side, qty=order.qty,
        entry_price=float(price), stop_loss=order.stop_loss,
        take_profit=order.take_profit, status="open", mode=order.mode,
    )
    db.add(pos)
    await db.commit()
    await db.refresh(order)
    return order


async def close_position(db: AsyncSession, pos: TradingPosition,
                         exit_price: float, reason: str) -> TradingPosition:
    """Realized PnL math for paper positions; updates account equity and
    rolling daily loss counter used by the risk gate."""
    pv = market.point_value(pos.instrument)
    direction = 1 if pos.side == "long" else -1
    pnl = (exit_price - pos.entry_price) * direction * pos.qty * pv
    pos.exit_price = exit_price
    pos.realized_pnl_usd = round(pnl, 2)
    pos.status = "closed"
    pos.close_reason = reason
    pos.closed_at = _now()

    acct = (await db.execute(select(TradingAccount).where(
        TradingAccount.id == pos.account_id))).scalar_one_or_none()
    if acct is not None:
        acct.equity_usd = round(acct.equity_usd + pnl, 2)
        acct.peak_equity_usd = max(acct.peak_equity_usd, acct.equity_usd)
        limits = await get_or_create_limits(db, pos.organization_id)
        _reset_daily_if_needed(limits)
        limits.daily_realized_pnl_usd = round(
            limits.daily_realized_pnl_usd + pnl, 2)
        # consecutive-loss counter: loss badhata hai, win/tie reset
        if pnl < 0:
            limits.consecutive_losses = (limits.consecutive_losses or 0) + 1
        else:
            limits.consecutive_losses = 0
        await db.commit()
    await db.refresh(pos)
    return pos


# ------------------------------------------------------- position monitor

async def monitor_positions(db: AsyncSession | None = None) -> dict:
    """Scheduler hook: check open positions against fresh candles and
    auto-close on stop/target hit (paper). Emergency-stop orgs skipped.
    Returns {checked, closed} for the scheduler log."""
    if db is None:
        from app.core.database import SessionLocal

        async with SessionLocal() as session:
            return await monitor_positions(session)

    from app.models.work import EmergencyStop

    open_pos = (await db.execute(select(TradingPosition).where(
        TradingPosition.status == "open"))).scalars().all()
    closed = 0
    for pos in open_pos:
        stop = await db.get(EmergencyStop, pos.organization_id)
        if stop and stop.active:
            continue
        data = await market.fetch_candles(pos.instrument, "5m", 5)
        if not data["candles"]:
            continue
        highs = [c["high"] for c in data["candles"]]
        lows = [c["low"] for c in data["candles"]]
        last = data["candles"][-1]["close"]
        reason = None
        exit_price = None
        if pos.stop_loss is not None:
            if (pos.side == "long" and min(lows) <= pos.stop_loss) or \
               (pos.side == "short" and max(highs) >= pos.stop_loss):
                reason, exit_price = "stop", pos.stop_loss
        if reason is None and pos.take_profit is not None:
            if (pos.side == "long" and max(highs) >= pos.take_profit) or \
               (pos.side == "short" and lows <= pos.take_profit):
                reason, exit_price = "target", pos.take_profit
        if reason is None:
            continue
        # price may have gapped past the level — never better than level
        if pos.side == "long" and exit_price > last:
            exit_price = last
        if pos.side == "short" and exit_price < last:
            exit_price = last
        await close_position(db, pos, float(exit_price), reason)
        closed += 1
        logger.info("monitor: %s %s closed @ %s (%s, pnl in account)",
                    pos.side, pos.instrument, exit_price, reason)
    return {"checked": len(open_pos), "closed": closed}


# -------------------------------------------------------------- backtest

def backtest(rules: dict, candles: list[dict],
             capital: float = 500.0, risk_per_trade: float = 10.0,
             point_value: float = 2.0) -> dict:
    """Honest vector-free backtest on provided candles.

    Fixed-fraction sizing: qty = min(risk_per_trade / stop_distance).
    Returns computed stats ONLY from these trades — no invented numbers.
    """
    trades: list[dict] = []
    equity = capital
    peak = capital
    max_dd = 0.0
    equity_curve = [capital]
    open_trade: dict | None = None

    for i in range(30, len(candles)):
        window = candles[:i + 1]
        verdict = evaluate_signal(rules, window)
        c = candles[i]
        if open_trade:
            hit_stop = (c["low"] <= open_trade["stop"]
                        if open_trade["side"] == "long"
                        else c["high"] >= open_trade["stop"])
            hit_tp = (c["high"] >= open_trade["tp"]
                      if open_trade["side"] == "long"
                      else c["low"] <= open_trade["tp"])
            exit_price = None
            if hit_stop:
                exit_price = open_trade["stop"]
            elif hit_tp:
                exit_price = open_trade["tp"]
            if exit_price is not None:
                d = 1 if open_trade["side"] == "long" else -1
                pnl = (exit_price - open_trade["entry"]) * d * \
                    open_trade["qty"] * point_value
                equity += pnl
                peak = max(peak, equity)
                max_dd = max(max_dd, (peak - equity) / peak * 100)
                trades.append({**open_trade, "exit": exit_price,
                               "pnl": round(pnl, 2)})
                open_trade = None
            equity_curve.append(round(equity, 2))
            continue

        if verdict["direction"] in ("long", "short"):
            stop_dist = abs(verdict["price"] - verdict["stop_loss"])
            if stop_dist <= 0:
                continue
            qty = max(1, int(risk_per_trade / (stop_dist * point_value)))
            open_trade = {"side": verdict["direction"],
                          "entry": verdict["price"],
                          "stop": verdict["stop_loss"],
                          "tp": verdict["take_profit"], "qty": qty,
                          "ts": str(c.get("ts", ""))}
        equity_curve.append(round(equity, 2))

    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] <= 0]
    total = sum(t["pnl"] for t in trades)
    return {
        "trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(len(wins) / len(trades) * 100, 1)
        if trades else 0.0,
        "net_pnl_usd": round(total, 2),
        "final_equity_usd": round(equity, 2),
        "max_drawdown_pct": round(max_dd, 2),
        "avg_win_usd": round(sum(t["pnl"] for t in wins) / len(wins), 2)
        if wins else 0.0,
        "avg_loss_usd": round(sum(t["pnl"] for t in losses) / len(losses), 2)
        if losses else 0.0,
        "profit_factor": round(abs(sum(t["pnl"] for t in wins) /
                                   sum(t["pnl"] for t in losses)), 2)
        if losses and sum(t["pnl"] for t in losses) != 0 else None,
        "candles_used": len(candles),
        "note": ("Computed strictly from the provided candles. "
                 "Past performance never guarantees future results."),
    }
