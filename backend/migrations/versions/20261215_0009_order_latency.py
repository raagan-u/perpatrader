"""Persist per-order latency from market data to venue acknowledgement.

Revision ID: 20261215_0009
Revises: 20261214_0008
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261215_0009"
down_revision: str | None = "20261214_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("market_data_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("orders", sa.Column("latency_ms", sa.Integer(), nullable=True))
    op.create_index("ix_orders_network_latency", "orders", ["network", "latency_ms"])


def downgrade() -> None:
    op.drop_index("ix_orders_network_latency", table_name="orders")
    op.drop_column("orders", "latency_ms")
    op.drop_column("orders", "market_data_at")
