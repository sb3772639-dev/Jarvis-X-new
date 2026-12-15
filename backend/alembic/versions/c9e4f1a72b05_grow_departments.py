"""Trading department + dropshipping department + notifications tables.

Revision ID: c9e4f1a72b05
Revises: a81d37c9e614
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c9e4f1a72b05"
down_revision: Union[str, Sequence[str], None] = "a81d37c9e614"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NOW = sa.text("(CURRENT_TIMESTAMP)")


def _ts() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    # ---------------------------------------------------- trading (8)
    op.create_table(
        "trading_accounts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("timeframe", sa.String(length=10), nullable=False),
        sa.Column("capital_usd", sa.Float(), nullable=False),
        sa.Column("equity_usd", sa.Float(), nullable=False),
        sa.Column("peak_equity_usd", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("live_authorized", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", _ts(), server_default=NOW, nullable=False),
        sa.Column("updated_at", _ts(), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trading_accounts_organization_id",
                    "trading_accounts", ["organization_id"])

    op.create_table(
        "trading_risk_limits",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("max_risk_per_trade_usd", sa.Float(), nullable=False),
        sa.Column("max_daily_loss_usd", sa.Float(), nullable=False),
        sa.Column("max_drawdown_pct", sa.Float(), nullable=False),
        sa.Column("max_open_positions", sa.Integer(), nullable=False),
        sa.Column("live_trading_enabled", sa.Boolean(), nullable=False),
        sa.Column("halted", sa.Boolean(), nullable=False),
        sa.Column("halt_reason", sa.Text(), nullable=True),
        sa.Column("daily_realized_pnl_usd", sa.Float(), nullable=False),
        sa.Column("daily_loss_reset_on", sa.String(length=10),
                  nullable=True),
        sa.Column("updated_at", _ts(), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("organization_id"),
    )

    op.create_table(
        "trading_strategies",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("timeframe", sa.String(length=10), nullable=False),
        sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("last_backtest", sa.JSON(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", _ts(), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trading_strategies_organization_id",
                    "trading_strategies", ["organization_id"])

    op.create_table(
        "trading_signals",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("strategy_id", sa.String(length=36), nullable=True),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("timeframe", sa.String(length=10), nullable=False),
        sa.Column("direction", sa.String(length=10), nullable=False),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("stop_loss", sa.Float(), nullable=True),
        sa.Column("take_profit", sa.Float(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", _ts(), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trading_signals_organization_id",
                    "trading_signals", ["organization_id"])

    op.create_table(
        "trading_orders",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("signal_id", sa.String(length=36), nullable=True),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("side", sa.String(length=10), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("order_type", sa.String(length=10), nullable=False),
        sa.Column("limit_price", sa.Float(), nullable=True),
        sa.Column("stop_price", sa.Float(), nullable=True),
        sa.Column("stop_loss", sa.Float(), nullable=True),
        sa.Column("take_profit", sa.Float(), nullable=True),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("filled_price", sa.Float(), nullable=True),
        sa.Column("filled_at", _ts(), nullable=True),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("approval_id", sa.String(length=36), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", _ts(), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trading_orders_organization_id",
                    "trading_orders", ["organization_id"])
    op.create_index("ix_trading_orders_account_id",
                    "trading_orders", ["account_id"])
    op.create_index("ix_trading_orders_status", "trading_orders", ["status"])
    op.create_index("ix_trading_orders_created_at",
                    "trading_orders", ["created_at"])

    op.create_table(
        "trading_positions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("account_id", sa.String(length=36), nullable=False),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("side", sa.String(length=10), nullable=False),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("exit_price", sa.Float(), nullable=True),
        sa.Column("stop_loss", sa.Float(), nullable=True),
        sa.Column("take_profit", sa.Float(), nullable=True),
        sa.Column("realized_pnl_usd", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("close_reason", sa.String(length=30), nullable=True),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("opened_at", _ts(), server_default=NOW, nullable=False),
        sa.Column("closed_at", _ts(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trading_positions_organization_id",
                    "trading_positions", ["organization_id"])
    op.create_index("ix_trading_positions_account_id",
                    "trading_positions", ["account_id"])
    op.create_index("ix_trading_positions_status",
                    "trading_positions", ["status"])

    op.create_table(
        "trading_journals",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("position_id", sa.String(length=36), nullable=True),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("emotion", sa.String(length=40), nullable=True),
        sa.Column("lesson", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", _ts(), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trading_journals_organization_id",
                    "trading_journals", ["organization_id"])

    op.create_table(
        "market_candles",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("instrument", sa.String(length=20), nullable=False),
        sa.Column("timeframe", sa.String(length=10), nullable=False),
        sa.Column("ts", _ts(), nullable=False),
        sa.Column("open", sa.Float(), nullable=False),
        sa.Column("high", sa.Float(), nullable=False),
        sa.Column("low", sa.Float(), nullable=False),
        sa.Column("close", sa.Float(), nullable=False),
        sa.Column("volume", sa.Float(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_market_candles_organization_id",
                    "market_candles", ["organization_id"])
    op.create_index("ix_market_candles_instrument",
                    "market_candles", ["instrument"])
    op.create_index("ix_market_candles_timeframe",
                    "market_candles", ["timeframe"])
    op.create_index("ix_market_candles_ts", "market_candles", ["ts"])

    # ------------------------------------------------- dropshipping (4)
    op.create_table(
        "drop_products",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("title", sa.String(length=400), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("category", sa.String(length=120), nullable=True),
        sa.Column("source", sa.String(length=60), nullable=False),
        sa.Column("source_url", sa.String(length=600), nullable=True),
        sa.Column("unit_cost_usd", sa.Float(), nullable=False),
        sa.Column("shipping_usd", sa.Float(), nullable=False),
        sa.Column("platform_fee_pct", sa.Float(), nullable=False),
        sa.Column("ads_cost_usd", sa.Float(), nullable=False),
        sa.Column("selling_price_usd", sa.Float(), nullable=False),
        sa.Column("profit_usd", sa.Float(), nullable=False),
        sa.Column("margin_pct", sa.Float(), nullable=False),
        sa.Column("margin_source", sa.String(length=30), nullable=False),
        sa.Column("research", sa.JSON(), nullable=True),
        sa.Column("shopify_product_id", sa.String(length=40),
                  nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("created_at", _ts(), server_default=NOW, nullable=False),
        sa.Column("updated_at", _ts(), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_drop_products_organization_id",
                    "drop_products", ["organization_id"])
    op.create_index("ix_drop_products_created_at",
                    "drop_products", ["created_at"])

    op.create_table(
        "drop_suppliers",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("website", sa.String(length=600), nullable=True),
        sa.Column("country", sa.String(length=80), nullable=True),
        sa.Column("contact_email", sa.String(length=320), nullable=True),
        sa.Column("verification", sa.String(length=30), nullable=False),
        sa.Column("verification_note", sa.Text(), nullable=True),
        sa.Column("lead_time_days", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", _ts(), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_drop_suppliers_organization_id",
                    "drop_suppliers", ["organization_id"])

    op.create_table(
        "drop_orders",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("order_number", sa.String(length=40), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=True),
        sa.Column("product_title", sa.String(length=400), nullable=False),
        sa.Column("customer_name", sa.String(length=255), nullable=True),
        sa.Column("customer_email", sa.String(length=320), nullable=True),
        sa.Column("qty", sa.Integer(), nullable=False),
        sa.Column("unit_cost_usd", sa.Float(), nullable=False),
        sa.Column("selling_price_usd", sa.Float(), nullable=False),
        sa.Column("shipping_paid_usd", sa.Float(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("fulfillment_confirmed", sa.Boolean(), nullable=False),
        sa.Column("tracking_number", sa.String(length=120), nullable=True),
        sa.Column("supplier_id", sa.String(length=36), nullable=True),
        sa.Column("shopify_order_id", sa.String(length=40), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", _ts(), server_default=NOW, nullable=False),
        sa.Column("updated_at", _ts(), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_drop_orders_organization_id",
                    "drop_orders", ["organization_id"])
    op.create_index("ix_drop_orders_order_number",
                    "drop_orders", ["order_number"])
    op.create_index("ix_drop_orders_status", "drop_orders", ["status"])
    op.create_index("ix_drop_orders_created_at",
                    "drop_orders", ["created_at"])

    op.create_table(
        "drop_research_queries",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("query", sa.String(length=300), nullable=False),
        sa.Column("provider", sa.String(length=60), nullable=False),
        sa.Column("result_count", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("results", sa.JSON(), nullable=True),
        sa.Column("created_at", _ts(), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_drop_research_queries_organization_id",
                    "drop_research_queries", ["organization_id"])
    op.create_index("ix_drop_research_queries_created_at",
                    "drop_research_queries", ["created_at"])

    # ------------------------------------------------ notifications (1)
    op.create_table(
        "notifications",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("organization_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=36), nullable=True),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("link", sa.String(length=300), nullable=True),
        sa.Column("read_at", _ts(), nullable=True),
        sa.Column("created_at", _ts(), server_default=NOW, nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notifications_organization_id",
                    "notifications", ["organization_id"])
    op.create_index("ix_notifications_user_id", "notifications", ["user_id"])
    op.create_index("ix_notifications_created_at",
                    "notifications", ["created_at"])


def downgrade() -> None:
    op.drop_table("notifications")
    op.drop_table("drop_research_queries")
    op.drop_table("drop_orders")
    op.drop_table("drop_suppliers")
    op.drop_table("drop_products")
    op.drop_table("market_candles")
    op.drop_table("trading_journals")
    op.drop_table("trading_positions")
    op.drop_table("trading_orders")
    op.drop_table("trading_signals")
    op.drop_table("trading_strategies")
    op.drop_table("trading_risk_limits")
    op.drop_table("trading_accounts")
