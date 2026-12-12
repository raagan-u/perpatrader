"""Add point-in-time Hyperliquid market observations.

Revision ID: 20261211_0002
Revises: 20261211_0001
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261211_0002"
down_revision: str | None = "20261211_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB = postgresql.JSONB(astext_type=sa.Text())
NUMBER = sa.Numeric(38, 18)


def _candle_columns() -> list[sa.Column[object]]:
    return [
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("source_id", sa.String(256), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("network", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("interval", sa.String(8), nullable=False),
        sa.Column("open_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("close_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", NUMBER, nullable=False),
        sa.Column("high", NUMBER, nullable=False),
        sa.Column("low", NUMBER, nullable=False),
        sa.Column("close", NUMBER, nullable=False),
        sa.Column("volume", NUMBER, nullable=False),
        sa.Column("trade_count", sa.Integer(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "market_candles",
        *_candle_columns(),
        sa.PrimaryKeyConstraint("id", name="pk_market_candles"),
        sa.UniqueConstraint("source_id", name="uq_market_candles_source_id"),
    )
    op.create_index(
        "ix_market_candles_lookup",
        "market_candles",
        ["network", "symbol", "interval", "open_time"],
    )

    op.create_table(
        "forming_candle_observations",
        *_candle_columns(),
        sa.PrimaryKeyConstraint("id", name="pk_forming_candle_observations"),
        sa.UniqueConstraint("source_id", name="uq_forming_candle_observations_source_id"),
    )
    op.create_index(
        "ix_forming_candles_lookup",
        "forming_candle_observations",
        ["network", "symbol", "interval", "available_at"],
    )

    op.create_table(
        "funding_rate_observations",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("source_id", sa.String(256), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("network", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("event_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("rate", NUMBER, nullable=False),
        sa.Column("premium", NUMBER, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_funding_rate_observations"),
        sa.UniqueConstraint("source_id", name="uq_funding_rate_observations_source_id"),
    )
    op.create_index(
        "ix_funding_rates_lookup",
        "funding_rate_observations",
        ["network", "symbol", "event_time"],
    )

    op.create_table(
        "perp_market_snapshots",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("source_id", sa.String(256), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("network", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("mark_price", NUMBER, nullable=False),
        sa.Column("oracle_price", NUMBER, nullable=False),
        sa.Column("mid_price", NUMBER),
        sa.Column("funding_rate", NUMBER, nullable=False),
        sa.Column("open_interest", NUMBER, nullable=False),
        sa.Column("day_notional_volume", NUMBER, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_perp_market_snapshots"),
        sa.UniqueConstraint("source_id", name="uq_perp_market_snapshots_source_id"),
    )
    op.create_index(
        "ix_perp_market_snapshots_lookup",
        "perp_market_snapshots",
        ["network", "symbol", "available_at"],
    )

    op.create_table(
        "orderbook_snapshots",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("source_id", sa.String(256), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column("network", sa.String(16), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bids", JSONB, nullable=False),
        sa.Column("asks", JSONB, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_orderbook_snapshots"),
        sa.UniqueConstraint("source_id", name="uq_orderbook_snapshots_source_id"),
    )
    op.create_index(
        "ix_orderbook_snapshots_lookup",
        "orderbook_snapshots",
        ["network", "symbol", "available_at"],
    )


def downgrade() -> None:
    op.drop_table("orderbook_snapshots")
    op.drop_table("perp_market_snapshots")
    op.drop_table("funding_rate_observations")
    op.drop_table("forming_candle_observations")
    op.drop_table("market_candles")
