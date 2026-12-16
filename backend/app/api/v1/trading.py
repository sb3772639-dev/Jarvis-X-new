"""Trading department API — paper-first, risk-gated, honest data.

Safety (spec §9):
- default mode = paper; live orders only after risk.live_trading_enabled +
  account.live_authorized + admin/owner authorization, and even then a live
  order stays pending until a broker integration actually exists — we never
  fabricate fills (no broker = honest rejection, not fake success).
- risk halt is sticky: only admin/owner can resume, with explicit confirm.
- every price/signal carries its source (yahoo|demo).
"""
from __future__ import annotations

import logging
import re
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.audit import record_audit
from app.core.deps import CurrentUser, DbSession, require_permission
from app.core.errors import NotFound, ValidationFailed
from app.models.trading import (
    TradingAccount,
    TradingJournal,
    TradingOrder,
    TradingPosition,
    TradingRiskLimit,
    TradingSignal,
    TradingStrategy,
)
from app.modules.trading import (
    backtest,
    check_order,
    close_position,
    generate_signal,
    get_or_create_limits,
    paper_execute,
)
from app.modules.trading import data as market

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/trading", tags=["trading"])

ViewDep = Annotated[CurrentUser, Depends(require_permission("trading.view"))]
ManageDep = Annotated[
    CurrentUser, Depends(require_permission("trading.manage"))]


def _id() -> str:
    return str(uuid.uuid4())


def _require_admin(ctx: CurrentUser, what: str) -> None:
    if ctx.role not in ("admin", "owner"):
        raise ValidationFailed(
            f"{what} requires admin or owner role (you are {ctx.role}).")


# ------------------------------------------------------------------ input

class AccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    instrument: str = Field(default="MNQ", max_length=20)
    timeframe: str = Field(default="5m", max_length=10)
    capital_usd: float = Field(default=500.0, gt=0, le=1_000_000)


_HM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class RiskIn(BaseModel):
    max_risk_per_trade_usd: float | None = Field(default=None, gt=0)
    max_daily_loss_usd: float | None = Field(default=None, gt=0)
    max_drawdown_pct: float | None = Field(default=None, gt=0, le=100)
    max_open_positions: int | None = Field(default=None, ge=1, le=50)
    live_trading_enabled: bool | None = None
    # risk caps (D2) — None = is update me chhorna (existing semantics);
    # 0 = cap OFF (owner explicitly disabled)
    max_consecutive_losses: int | None = Field(default=None, ge=0, le=100)
    max_daily_trades: int | None = Field(default=None, ge=0, le=1000)
    min_risk_reward: float | None = Field(default=None, ge=0, le=100)
    signal_dedup_minutes: int | None = Field(default=None, ge=0, le=1440)
    # blackout window HH:MM UTC — "" = clear, warna dono side chahiye
    blackout_start: str | None = Field(default=None, max_length=5)
    blackout_end: str | None = Field(default=None, max_length=5)


class StrategyIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    timeframe: str = Field(default="5m", max_length=10)
    rules: dict[str, Any] = Field(default_factory=dict)


class OrderIn(BaseModel):
    account_id: str
    side: str = Field(pattern="^(buy|sell)$")
    qty: int = Field(default=1, ge=1, le=100)
    order_type: str = Field(default="market", pattern="^(market|limit)$")
    limit_price: float | None = Field(default=None, gt=0)
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit: float | None = Field(default=None, gt=0)
    signal_id: str | None = None
    mode: str = Field(default="paper", pattern="^(paper|live)$")


class CloseIn(BaseModel):
    reason: str = Field(default="manual", max_length=30)


class JournalIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    notes: str | None = Field(default=None, max_length=10_000)
    emotion: str | None = Field(default=None, max_length=40)
    lesson: str | None = Field(default=None, max_length=10_000)
    position_id: str | None = None


# --------------------------------------------------------------- helpers

async def _account(db, org_id: str, account_id: str) -> TradingAccount:
    row = await db.scalar(select(TradingAccount).where(
        TradingAccount.id == account_id,
        TradingAccount.organization_id == org_id))
    if not row:
        raise NotFound("Trading account")
    return row


def _acct_dict(a: TradingAccount) -> dict:
    return {
        "id": a.id, "name": a.name, "mode": a.mode,
        "instrument": a.instrument, "timeframe": a.timeframe,
        "capital_usd": a.capital_usd, "equity_usd": a.equity_usd,
        "peak_equity_usd": a.peak_equity_usd, "status": a.status,
        "live_authorized": a.live_authorized,
        "created_at": a.created_at.isoformat() if a.created_at else None,
    }


def _risk_dict(r: TradingRiskLimit) -> dict:
    return {
        "max_risk_per_trade_usd": r.max_risk_per_trade_usd,
        "max_daily_loss_usd": r.max_daily_loss_usd,
        "max_drawdown_pct": r.max_drawdown_pct,
        "max_open_positions": r.max_open_positions,
        "live_trading_enabled": r.live_trading_enabled,
        "halted": r.halted, "halt_reason": r.halt_reason,
        "daily_realized_pnl_usd": r.daily_realized_pnl_usd,
        "daily_loss_reset_on": r.daily_loss_reset_on,
        # risk caps (D2)
        "max_consecutive_losses": r.max_consecutive_losses,
        "max_daily_trades": r.max_daily_trades,
        "min_risk_reward": r.min_risk_reward,
        "signal_dedup_minutes": r.signal_dedup_minutes,
        "blackout_start": r.blackout_start,
        "blackout_end": r.blackout_end,
        "daily_trade_count": r.daily_trade_count or 0,
        "consecutive_losses": r.consecutive_losses or 0,
    }


def _order_dict(o: TradingOrder) -> dict:
    return {
        "id": o.id, "account_id": o.account_id, "instrument": o.instrument,
        "side": o.side, "qty": o.qty, "order_type": o.order_type,
        "limit_price": o.limit_price, "stop_loss": o.stop_loss,
        "take_profit": o.take_profit, "mode": o.mode, "status": o.status,
        "filled_price": o.filled_price,
        "filled_at": o.filled_at.isoformat() if o.filled_at else None,
        "rejection_reason": o.rejection_reason,
        "source": o.source,
        "created_at": o.created_at.isoformat() if o.created_at else None,
    }


def _pos_dict(p: TradingPosition) -> dict:
    return {
        "id": p.id, "account_id": p.account_id, "instrument": p.instrument,
        "side": p.side, "qty": p.qty, "entry_price": p.entry_price,
        "exit_price": p.exit_price, "stop_loss": p.stop_loss,
        "take_profit": p.take_profit,
        "realized_pnl_usd": p.realized_pnl_usd, "status": p.status,
        "close_reason": p.close_reason, "mode": p.mode,
        "opened_at": p.opened_at.isoformat() if p.opened_at else None,
        "closed_at": p.closed_at.isoformat() if p.closed_at else None,
    }


# ------------------------------------------------------------- accounts

@router.get("/status")
async def status(ctx: ViewDep, db: DbSession) -> dict:
    """Engine honesty snapshot — live state, data provider, risk gate."""
    limits = await get_or_create_limits(db, ctx.org_id)
    accts = (await db.execute(select(TradingAccount).where(
        TradingAccount.organization_id == ctx.org_id))).scalars().all()
    return {
        "mode_default": "paper",
        "live_trading_enabled": limits.live_trading_enabled,
        "live_status": (
            "enabled" if limits.live_trading_enabled
            else "disabled — paper only until owner enables it"),
        "broker_status": (
            "not_configured" if not _broker_configured()
            else "configured"),
        "broker_hint": (
            "Set BROKER_API_KEY in backend/.env to connect a broker; "
            "until then live orders are honestly rejected, never faked."
            if not _broker_configured() else ""),
        "data_provider": "yahoo_finance_free (fallback = labeled demo)",
        "halted": limits.halted, "halt_reason": limits.halt_reason,
        "accounts": len(accts),
        "risk": _risk_dict(limits),
    }


def _broker_configured() -> bool:
    from app.core.config import settings
    return bool(getattr(settings, "broker_api_key", ""))


@router.get("/accounts")
async def list_accounts(ctx: ViewDep, db: DbSession) -> list[dict]:
    rows = (await db.execute(select(TradingAccount).where(
        TradingAccount.organization_id == ctx.org_id).order_by(
        TradingAccount.created_at.desc()))).scalars().all()
    return [_acct_dict(a) for a in rows]


@router.post("/accounts", status_code=201)
async def create_account(ctx: ManageDep, db: DbSession,
                         body: AccountIn) -> dict:
    """New accounts always start PAPER — live needs separate authorization."""
    if body.instrument.upper() not in market.INSTRUMENTS:
        raise ValidationFailed(
            f"Unknown instrument {body.instrument}. Supported: "
            f"{', '.join(market.INSTRUMENTS)}")
    acct = TradingAccount(
        id=_id(), organization_id=ctx.org_id, name=body.name,
        mode="paper", instrument=body.instrument.upper(),
        timeframe=body.timeframe, capital_usd=body.capital_usd,
        equity_usd=body.capital_usd, peak_equity_usd=body.capital_usd,
        created_by=ctx.user_id,
    )
    db.add(acct)
    await get_or_create_limits(db, ctx.org_id)
    await db.commit()
    await db.refresh(acct)
    await record_audit(db, organization_id=ctx.org_id,
                       action="trading.account.create",
                       actor_user_id=ctx.user_id, entity="trading_account",
                       entity_id=acct.id,
                       detail={"mode": "paper", "instrument": acct.instrument},
                       commit=True)
    return _acct_dict(acct)


@router.post("/accounts/{account_id}/authorize-live")
async def authorize_live(ctx: ViewDep, db: DbSession,
                         account_id: str) -> dict:
    """Owner/admin explicit live authorization (spec: manual + confirmed)."""
    _require_admin(ctx, "Live trading authorization")
    limits = await get_or_create_limits(db, ctx.org_id)
    if not limits.live_trading_enabled:
        raise ValidationFailed(
            "Enable live_trading_enabled in risk limits first.")
    acct = await _account(db, ctx.org_id, account_id)
    acct.mode = "live"
    acct.live_authorized = True
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="trading.account.authorize_live",
                       actor_user_id=ctx.user_id, entity="trading_account",
                       entity_id=acct.id, commit=True)
    return _acct_dict(acct)


# ------------------------------------------------------------------ risk

@router.get("/risk")
async def get_risk(ctx: ViewDep, db: DbSession) -> dict:
    return _risk_dict(await get_or_create_limits(db, ctx.org_id))


@router.put("/risk")
async def put_risk(ctx: ManageDep, db: DbSession,
                   body: RiskIn) -> dict:
    limits = await get_or_create_limits(db, ctx.org_id)
    if body.live_trading_enabled is True and ctx.role not in ("admin",
                                                              "owner"):
        raise ValidationFailed(
            "Only admin/owner may enable live trading.")
    for field in ("max_risk_per_trade_usd", "max_daily_loss_usd",
                  "max_drawdown_pct", "max_open_positions",
                  "live_trading_enabled", "max_consecutive_losses",
                  "max_daily_trades", "min_risk_reward",
                  "signal_dedup_minutes"):
        val = getattr(body, field)
        if val is not None:
            setattr(limits, field, val)
    # blackout window: "" = clear; warna dono side valid HH:MM + alag
    bs, be = body.blackout_start, body.blackout_end
    if bs == "" or be == "":
        if bs in ("", None) and be in ("", None):
            limits.blackout_start = None
            limits.blackout_end = None
        else:
            raise ValidationFailed(
                "Blackout clear karne ke liye start aur end dono khaali "
                "chhodein; warna dono HH:MM (UTC) dein.")
    elif bs is not None or be is not None:
        if not (bs and be and _HM.match(bs) and _HM.match(be)):
            raise ValidationFailed(
                "Blackout window: start aur end dono valid HH:MM (UTC) "
                "hone chahiye (jaise 13:00).")
        if bs == be:
            raise ValidationFailed(
                "Blackout start aur end same nahi ho sakte (wo poora din "
                "block kar deta).")
        limits.blackout_start = bs
        limits.blackout_end = be
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="trading.risk.update",
                       actor_user_id=ctx.user_id, entity="trading_risk",
                       entity_id=limits.id, detail=body.model_dump(),
                       commit=True)
    return _risk_dict(limits)


@router.post("/risk/resume")
async def resume(ctx: ViewDep, db: DbSession,
                 confirm: bool = Query(False)) -> dict:
    """Clear a risk halt — admin/owner + explicit confirmation only."""
    _require_admin(ctx, "Risk-halt resume")
    if not confirm:
        raise ValidationFailed(
            "confirm=true required to resume after a risk halt.")
    limits = await get_or_create_limits(db, ctx.org_id)
    limits.halted = False
    limits.halt_reason = None
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="trading.risk.resume",
                       actor_user_id=ctx.user_id, entity="trading_risk",
                       entity_id=limits.id, commit=True)
    return _risk_dict(limits)


# ------------------------------------------------------------- strategies

@router.get("/strategies")
async def list_strategies(ctx: ViewDep, db: DbSession) -> list[dict]:
    rows = (await db.execute(select(TradingStrategy).where(
        TradingStrategy.organization_id == ctx.org_id).order_by(
        TradingStrategy.created_at.desc()))).scalars().all()
    return [{
        "id": s.id, "name": s.name, "description": s.description,
        "timeframe": s.timeframe, "rules": s.rules, "status": s.status,
        "last_backtest": s.last_backtest,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    } for s in rows]


@router.post("/strategies", status_code=201)
async def create_strategy(ctx: ManageDep, db: DbSession,
                          body: StrategyIn) -> dict:
    s = TradingStrategy(id=_id(), organization_id=ctx.org_id,
                        name=body.name, description=body.description,
                        timeframe=body.timeframe, rules=body.rules,
                        status="active", created_by=ctx.user_id)
    db.add(s)
    await db.commit()
    await db.refresh(s)
    return {"id": s.id, "name": s.name, "timeframe": s.timeframe,
            "rules": s.rules, "status": s.status, "last_backtest": None}


@router.post("/strategies/{strategy_id}/backtest")
async def run_backtest(ctx: ViewDep, db: DbSession,
                       strategy_id: str,
                       candles: int = Query(300, ge=60, le=1000)) -> dict:
    """Honest backtest on real (or labeled-demo) candles — stats computed
    strictly from those candles; never a promise of future returns."""
    s = await db.scalar(select(TradingStrategy).where(
        TradingStrategy.id == strategy_id,
        TradingStrategy.organization_id == ctx.org_id))
    if not s:
        raise NotFound("Strategy")
    instrument = "MNQ"
    acct = (await db.execute(select(TradingAccount).where(
        TradingAccount.organization_id == ctx.org_id).order_by(
        TradingAccount.created_at.asc()).limit(1))).scalar_one_or_none()
    if acct:
        instrument = acct.instrument
    data = await market.fetch_candles(instrument, s.timeframe, candles)
    stats = backtest(s.rules or {}, data["candles"],
                     point_value=market.point_value(instrument))
    stats["source"] = data["source"]
    stats["data_status"] = data["status"]
    if data.get("note"):
        stats["note"] = f"{stats['note']} | {data['note']}"
    s.last_backtest = stats
    await db.commit()
    await record_audit(db, organization_id=ctx.org_id,
                       action="trading.backtest.run",
                       actor_user_id=ctx.user_id, entity="trading_strategy",
                       entity_id=s.id,
                       detail={"trades": stats["trades"],
                               "win_rate": stats["win_rate_pct"],
                               "source": data["source"]}, commit=True)
    return stats


# ---------------------------------------------------------------- signals

@router.get("/signals")
async def list_signals(ctx: ViewDep, db: DbSession,
                       limit: int = Query(50, ge=1, le=200)) -> list[dict]:
    rows = (await db.execute(select(TradingSignal).where(
        TradingSignal.organization_id == ctx.org_id).order_by(
        TradingSignal.created_at.desc()).limit(limit))).scalars().all()
    return [{
        "id": s.id, "strategy_id": s.strategy_id, "instrument": s.instrument,
        "timeframe": s.timeframe, "direction": s.direction, "price": s.price,
        "stop_loss": s.stop_loss, "take_profit": s.take_profit,
        "confidence": s.confidence, "reason": s.reason, "source": s.source,
        "status": s.status,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    } for s in rows]


@router.post("/signals/generate", status_code=201)
async def create_signal(ctx: ManageDep, db: DbSession,
                        strategy_id: str) -> dict:
    """Run strategy on fresh candles -> persist a signal (or honest
    no_signal with the reason — never a forced pick)."""
    s = await db.scalar(select(TradingStrategy).where(
        TradingStrategy.id == strategy_id,
        TradingStrategy.organization_id == ctx.org_id))
    if not s:
        raise NotFound("Strategy")
    if (await get_or_create_limits(db, ctx.org_id)).halted:
        raise ValidationFailed("Risk halt active — new signals blocked.")
    result = await generate_signal(db, ctx.org_id, s)
    if result["status"] == "ok":
        sig = result["signal"]
        await record_audit(db, organization_id=ctx.org_id,
                           action="trading.signal.generate",
                           actor_user_id=ctx.user_id,
                           entity="trading_signal", entity_id=sig.id,
                           detail={"direction": sig.direction,
                                   "source": sig.source}, commit=True)
        return {"status": "ok", "source": result["source"],
                "data_status": result["data_status"],
                "signal": {"id": sig.id, "direction": sig.direction,
                           "price": sig.price, "stop_loss": sig.stop_loss,
                           "take_profit": sig.take_profit,
                           "reason": sig.reason, "source": sig.source},
                "note": result.get("note")}
    return result  # status=no_signal + honest reason


# ----------------------------------------------------------------- orders

@router.get("/orders")
async def list_orders(ctx: ViewDep, db: DbSession,
                      limit: int = Query(50, ge=1, le=200)) -> list[dict]:
    rows = (await db.execute(select(TradingOrder).where(
        TradingOrder.organization_id == ctx.org_id).order_by(
        TradingOrder.created_at.desc()).limit(limit))).scalars().all()
    return [_order_dict(o) for o in rows]


@router.post("/orders", status_code=201)
async def place_order(ctx: ManageDep, db: DbSession,
                      body: OrderIn) -> dict:
    """Risk-gated order. Paper fills through the simulated broker; live
    orders sit at pending_approval and only admin/owner may authorize —
    without a broker they are honestly rejected, never faked."""
    acct = await _account(db, ctx.org_id, body.account_id)
    limits = await get_or_create_limits(db, ctx.org_id)
    open_count = len((await db.execute(select(TradingPosition).where(
        TradingPosition.organization_id == ctx.org_id,
        TradingPosition.status == "open"))).scalars().all())

    # per-trade risk estimate: distance to stop x point value x qty
    risk_usd = 0.0
    if body.stop_loss and body.limit_price:
        risk_usd = abs(body.limit_price - body.stop_loss) * \
            market.point_value(acct.instrument) * body.qty
    elif body.stop_loss:
        data = await market.fetch_candles(acct.instrument, acct.timeframe, 1)
        last = data["candles"][-1]["close"] if data["candles"] else None
        if last:
            risk_usd = abs(last - body.stop_loss) * \
                market.point_value(acct.instrument) * body.qty

    if body.mode == "live":
        _require_admin(ctx, "Live order placement")
        if not limits.live_trading_enabled or not acct.live_authorized:
            raise ValidationFailed(
                "Live trading is disabled (risk limits / account not "
                "authorized). Paper trading only.")

    allowed, reason = check_order(limits, acct, open_count, body.qty,
                                  risk_usd)
    if allowed:
        # aaj ka trade count — allowed order hi cap consume karta hai
        limits.daily_trade_count = (limits.daily_trade_count or 0) + 1
    if not allowed:
        order = TradingOrder(
            id=_id(), organization_id=ctx.org_id, account_id=acct.id,
            instrument=acct.instrument, side=body.side, qty=body.qty,
            order_type=body.order_type, limit_price=body.limit_price,
            stop_loss=body.stop_loss, take_profit=body.take_profit,
            mode=body.mode, status="rejected", rejection_reason=reason,
            signal_id=body.signal_id, source="manual",
            created_by=ctx.user_id,
        )
        db.add(order)
        await db.commit()
        await db.refresh(order)
        if limits.halted:
            from app.modules.notifications import notify

            await notify(
                db, organization_id=ctx.org_id, kind="trading",
                title="🛑 Trading risk halt triggered",
                body=reason, link="/dashboard/trading")
            await db.commit()
        await record_audit(db, organization_id=ctx.org_id,
                           action="trading.order.rejected",
                           actor_user_id=ctx.user_id,
                           entity="trading_order", entity_id=order.id,
                           detail={"reason": reason}, commit=True)
        return {**_order_dict(order), "risk_blocked": True}

    status_ = "submitted"
    if body.mode == "live":
        status_ = "pending_approval"
    elif not _broker_configured() and body.mode == "paper":
        status_ = "submitted"  # paper fills locally — no broker needed

    order = TradingOrder(
        id=_id(), organization_id=ctx.org_id, account_id=acct.id,
        instrument=acct.instrument, side=body.side, qty=body.qty,
        order_type=body.order_type, limit_price=body.limit_price,
        stop_loss=body.stop_loss, take_profit=body.take_profit,
        mode=body.mode, status=status_, signal_id=body.signal_id,
        source="manual", created_by=ctx.user_id,
    )
    db.add(order)
    await db.commit()
    await db.refresh(order)

    if body.mode == "paper":
        order = await paper_execute(db, ctx.org_id, order)
        await record_audit(db, organization_id=ctx.org_id,
                           action="trading.order.paper_fill",
                           actor_user_id=ctx.user_id,
                           entity="trading_order", entity_id=order.id,
                           detail={"filled_price": order.filled_price,
                                   "qty": order.qty}, commit=True)
    else:
        await record_audit(db, organization_id=ctx.org_id,
                           action="trading.order.live_pending",
                           actor_user_id=ctx.user_id,
                           entity="trading_order", entity_id=order.id,
                           detail={"qty": order.qty}, commit=True)
    return _order_dict(order)


@router.post("/orders/{order_id}/authorize")
async def authorize_order(ctx: ViewDep, db: DbSession,
                          order_id: str) -> dict:
    """Admin/owner authorizes a pending LIVE order. If no broker is
    configured the order is honestly rejected — we never fake a fill."""
    _require_admin(ctx, "Live order authorization")
    order = await db.scalar(select(TradingOrder).where(
        TradingOrder.id == order_id,
        TradingOrder.organization_id == ctx.org_id))
    if not order:
        raise NotFound("Order")
    if order.status != "pending_approval":
        raise ValidationFailed(
            f"Order is {order.status}, not pending_approval.")
    if not _broker_configured():
        order.status = "rejected"
        order.rejection_reason = (
            "BLOCKED: no broker integration configured "
            "(BROKER_API_KEY empty in backend/.env). Order was NOT sent "
            "anywhere — configure a broker to enable live execution.")
        await db.commit()
        await record_audit(db, organization_id=ctx.org_id,
                           action="trading.order.live_blocked",
                           actor_user_id=ctx.user_id,
                           entity="trading_order", entity_id=order.id,
                           detail={"reason": order.rejection_reason},
                           commit=True)
        return _order_dict(order)
    # Broker configured but execution integration not yet implemented:
    order.status = "rejected"
    order.rejection_reason = (
        "BLOCKED: broker key present but execution adapter not "
        "implemented yet — order NOT sent. Paper trading remains active.")
    await db.commit()
    return _order_dict(order)


# -------------------------------------------------------------- positions

@router.get("/positions")
async def list_positions(ctx: ViewDep, db: DbSession,
                         status_: str | None = Query(None,
                                                     alias="status"),
                         limit: int = Query(100, ge=1, le=500),
                         ) -> list[dict]:
    q = select(TradingPosition).where(
        TradingPosition.organization_id == ctx.org_id)
    if status_ in ("open", "closed"):
        q = q.where(TradingPosition.status == status_)
    rows = (await db.execute(q.order_by(
        TradingPosition.opened_at.desc()).limit(limit))).scalars().all()
    return [_pos_dict(p) for p in rows]


@router.post("/positions/{position_id}/close")
async def close(ctx: ManageDep, db: DbSession, position_id: str,
                body: CloseIn) -> dict:
    pos = await db.scalar(select(TradingPosition).where(
        TradingPosition.id == position_id,
        TradingPosition.organization_id == ctx.org_id))
    if not pos:
        raise NotFound("Position")
    if pos.status != "open":
        raise ValidationFailed(f"Position already {pos.status}.")
    data = await market.fetch_candles(pos.instrument, "5m", 2)
    if not data["candles"]:
        raise ValidationFailed("No price data available to close position.")
    exit_price = data["candles"][-1]["close"]
    pos = await close_position(db, pos, float(exit_price), body.reason)
    await record_audit(db, organization_id=ctx.org_id,
                       action="trading.position.close",
                       actor_user_id=ctx.user_id, entity="trading_position",
                       entity_id=pos.id,
                       detail={"pnl": pos.realized_pnl_usd,
                               "reason": body.reason}, commit=True)
    return _pos_dict(pos)


# ------------------------------------------------------------ performance

@router.get("/performance")
async def performance(ctx: ViewDep, db: DbSession) -> dict:
    """Computed ONLY from stored closed trades + risk counters."""
    closed = (await db.execute(select(TradingPosition).where(
        TradingPosition.organization_id == ctx.org_id,
        TradingPosition.status == "closed"))).scalars().all()
    open_pos = (await db.execute(select(TradingPosition).where(
        TradingPosition.organization_id == ctx.org_id,
        TradingPosition.status == "open"))).scalars().all()
    limits = await get_or_create_limits(db, ctx.org_id)
    pnls = [p.realized_pnl_usd or 0.0 for p in closed]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]

    # equity curve from closed trades in order
    curve: list[dict] = []
    running = 0.0
    for p in sorted(closed, key=lambda x: x.closed_at or x.opened_at):
        running += p.realized_pnl_usd or 0.0
        curve.append({"t": p.closed_at.isoformat() if p.closed_at else None,
                      "equity": round(running, 2)})

    return {
        "closed_trades": len(closed),
        "open_positions": len(open_pos),
        "wins": len(wins), "losses": len(losses),
        "win_rate_pct": round(len(wins) / len(pnls) * 100, 1)
        if pnls else 0.0,
        "net_pnl_usd": round(sum(pnls), 2),
        "avg_win_usd": round(sum(wins) / len(wins), 2) if wins else 0.0,
        "avg_loss_usd": round(sum(losses) / len(losses), 2)
        if losses else 0.0,
        "best_trade_usd": round(max(pnls), 2) if pnls else 0.0,
        "worst_trade_usd": round(min(pnls), 2) if pnls else 0.0,
        "daily_realized_pnl_usd": limits.daily_realized_pnl_usd,
        "halted": limits.halted,
        "equity_curve": curve[-100:],
        "note": ("Computed strictly from your recorded paper trades. "
                 "No simulated profits — empty history shows zeros."),
    }


# ---------------------------------------------------------------- candles

@router.get("/candles")
async def candles(ctx: ViewDep,
                  instrument: str = Query("MNQ", max_length=20),
                  timeframe: str = Query("5m", max_length=10),
                  limit: int = Query(200, ge=10, le=500)) -> dict:
    """OHLCV for charts — real Yahoo data or clearly-labeled demo."""
    data = await market.fetch_candles(instrument.upper(), timeframe, limit)
    return {
        "status": data["status"], "source": data["source"],
        "note": data.get("note"),
        "candles": [{
            "ts": c["ts"].isoformat() if hasattr(c["ts"], "isoformat")
            else str(c["ts"]),
            "open": c["open"], "high": c["high"], "low": c["low"],
            "close": c["close"], "volume": c["volume"],
            "source": c["source"],
        } for c in data["candles"]],
    }


# ---------------------------------------------------------------- journal

@router.get("/journals")
async def list_journals(ctx: ViewDep, db: DbSession,
                        limit: int = Query(50, ge=1, le=200)) -> list[dict]:
    rows = (await db.execute(select(TradingJournal).where(
        TradingJournal.organization_id == ctx.org_id).order_by(
        TradingJournal.created_at.desc()).limit(limit))).scalars().all()
    return [{
        "id": j.id, "position_id": j.position_id, "title": j.title,
        "notes": j.notes, "emotion": j.emotion, "lesson": j.lesson,
        "created_at": j.created_at.isoformat() if j.created_at else None,
    } for j in rows]


@router.post("/journals", status_code=201)
async def create_journal(ctx: ManageDep, db: DbSession,
                         body: JournalIn) -> dict:
    j = TradingJournal(id=_id(), organization_id=ctx.org_id,
                       position_id=body.position_id, title=body.title,
                       notes=body.notes, emotion=body.emotion,
                       lesson=body.lesson, created_by=ctx.user_id)
    db.add(j)
    await db.commit()
    await db.refresh(j)
    return {"id": j.id, "title": j.title, "emotion": j.emotion}
