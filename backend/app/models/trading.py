"""Trading department models — paper-first, risk-controlled, honest data.

Safety rules encoded here (spec §9):
- mode defaults to `paper`; `live` only after explicit owner authorization.
- TradingRiskLimit is the single source of truth for risk guards; the
  risk engine halts new orders when limits are hit.
- Every price/signal stores its `source` (yahoo | demo | manual) — nothing
  is ever fabricated; demo data is labeled as demo.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class TradingAccount(Base):
    """A trading account — starts in paper mode with reference capital."""

    __tablename__ = "trading_accounts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(200))
    mode: Mapped[str] = mapped_column(String(10), default="paper")  # paper|live
    instrument: Mapped[str] = mapped_column(String(20), default="MNQ")
    timeframe: Mapped[str] = mapped_column(String(10), default="5m")
    capital_usd: Mapped[float] = mapped_column(Float, default=500.0)
    equity_usd: Mapped[float] = mapped_column(Float, default=500.0)
    peak_equity_usd: Mapped[float] = mapped_column(Float, default=500.0)
    status: Mapped[str] = mapped_column(String(20), default="active")
    # live mode stays locked until owner explicitly authorizes (checked in API)
    live_authorized: Mapped[bool] = mapped_column(Boolean, default=False)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
        onupdate=func.now())


class TradingRiskLimit(Base):
    """Org-level risk guard — one row; the engine consults it per order."""

    __tablename__ = "trading_risk_limits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), unique=True)
    max_risk_per_trade_usd: Mapped[float] = mapped_column(Float, default=10.0)
    max_daily_loss_usd: Mapped[float] = mapped_column(Float, default=25.0)
    max_drawdown_pct: Mapped[float] = mapped_column(Float, default=10.0)
    max_open_positions: Mapped[int] = mapped_column(Integer, default=2)
    # --- risk caps (D2): consecutive losses, daily trades, R:R, blackout ---
    # non-null + python default => ALTER patch bhi DEFAULT literal lagata hai
    max_consecutive_losses: Mapped[int] = mapped_column(Integer, default=3)
    max_daily_trades: Mapped[int] = mapped_column(Integer, default=10)
    min_risk_reward: Mapped[float] = mapped_column(Float, default=1.0)
    signal_dedup_minutes: Mapped[int] = mapped_column(Integer, default=30)
    # optional no-trade window, HH:MM UTC; both set together or neither
    blackout_start: Mapped[str | None] = mapped_column(String(5), nullable=True)
    blackout_end: Mapped[str | None] = mapped_column(String(5), nullable=True)
    # live trading master switch — False means ONLY paper orders allowed
    live_trading_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    # automatic halt when limits hit (engine sets; owner clears)
    halted: Mapped[bool] = mapped_column(Boolean, default=False)
    halt_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # rolling counters (reset daily by scheduler)
    daily_realized_pnl_usd: Mapped[float] = mapped_column(Float, default=0.0)
    daily_loss_reset_on: Mapped[str | None] = mapped_column(
        String(10), nullable=True)   # YYYY-MM-DD of last reset
    daily_trade_count: Mapped[int] = mapped_column(Integer, default=0)
    consecutive_losses: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(),
        onupdate=func.now())


class TradingStrategy(Base):
    """A strategy definition — rules JSON, testable via backtest."""

    __tablename__ = "trading_strategies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    timeframe: Mapped[str] = mapped_column(String(10), default="5m")
    # {"entry": {...}, "exit": {...}, "indicators": [...]} — evaluated by
    # app.modules.trading.strategy; preset = "ema_pullback_rsi"
    rules: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    # last backtest summary (honest computed stats, null = never tested)
    last_backtest: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now())


class TradingSignal(Base):
    """A signal produced by strategy/market analysis — never auto-executed
    into live orders; paper execution still passes the risk engine."""

    __tablename__ = "trading_signals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    strategy_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    instrument: Mapped[str] = mapped_column(String(20), default="MNQ")
    timeframe: Mapped[str] = mapped_column(String(10), default="5m")
    direction: Mapped[str] = mapped_column(String(10))       # long|short|flat
    price: Mapped[float] = mapped_column(Float)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    # yahoo | demo | manual — demo means clearly-labeled simulated candles
    source: Mapped[str] = mapped_column(String(20), default="demo")
    status: Mapped[str] = mapped_column(String(20), default="new")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now())


class TradingOrder(Base):
    """An order — paper fills via simulated broker; live requires approval
    + live_trading_enabled; every rejection carries an honest reason."""

    __tablename__ = "trading_orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    account_id: Mapped[str] = mapped_column(String(36), index=True)
    signal_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    instrument: Mapped[str] = mapped_column(String(20), default="MNQ")
    side: Mapped[str] = mapped_column(String(10))             # buy|sell
    qty: Mapped[int] = mapped_column(Integer, default=1)
    order_type: Mapped[str] = mapped_column(String(10), default="market")
    limit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    mode: Mapped[str] = mapped_column(String(10), default="paper")
    # pending_approval | approved | submitted | filled | rejected | cancelled
    status: Mapped[str] = mapped_column(String(20), default="submitted",
                                        index=True)
    filled_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    filled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    source: Mapped[str] = mapped_column(String(20), default="manual")
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True)


class TradingPosition(Base):
    """Open or closed position; closed rows are the trade history."""

    __tablename__ = "trading_positions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    account_id: Mapped[str] = mapped_column(String(36), index=True)
    instrument: Mapped[str] = mapped_column(String(20), default="MNQ")
    side: Mapped[str] = mapped_column(String(10))             # long|short
    qty: Mapped[int] = mapped_column(Integer, default=1)
    entry_price: Mapped[float] = mapped_column(Float)
    exit_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    stop_loss: Mapped[float | None] = mapped_column(Float, nullable=True)
    take_profit: Mapped[float | None] = mapped_column(Float, nullable=True)
    realized_pnl_usd: Mapped[float | None] = mapped_column(
        Float, nullable=True)
    status: Mapped[str] = mapped_column(String(10), default="open",
                                        index=True)  # open|closed
    close_reason: Mapped[str | None] = mapped_column(
        String(30), nullable=True)   # signal|stop|target|manual|halt
    mode: Mapped[str] = mapped_column(String(10), default="paper")
    opened_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True)


class TradingJournal(Base):
    """Trade journal — human notes + emotion tagging for psychology agent."""

    __tablename__ = "trading_journals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    position_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    emotion: Mapped[str | None] = mapped_column(String(40), nullable=True)
    lesson: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now())


class MarketCandle(Base):
    """Cached OHLCV candle — `source` says where it came from (yahoo/demo).
    Demo candles are stored with source='demo' and always labeled in UI."""

    __tablename__ = "market_candles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    organization_id: Mapped[str] = mapped_column(String(36), index=True)
    instrument: Mapped[str] = mapped_column(String(20), index=True)
    timeframe: Mapped[str] = mapped_column(String(10), index=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float, default=0.0)
    source: Mapped[str] = mapped_column(String(20), default="demo")

    __table_args__ = ({"sqlite_autoincrement": False},)
