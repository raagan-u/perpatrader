"""Add paper account, positions and fills.

Revision ID: 20261211_0005
Revises: 20261211_0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261211_0005"
down_revision: str | None = "20261211_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None
MONEY = sa.Numeric(38, 18)


def upgrade() -> None:
    op.create_table(
        "paper_accounts",
        sa.Column("actor_id", sa.String(128), primary_key=True),
        sa.Column("equity", MONEY, nullable=False),
        sa.Column("available_margin", MONEY, nullable=False),
        sa.Column("daily_pnl", MONEY, nullable=False),
        sa.Column("kill_switch_active", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "paper_positions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("quantity", MONEY, nullable=False),
        sa.Column("entry_price", MONEY, nullable=False),
        sa.Column("mark_price", MONEY, nullable=False),
        sa.Column("liquidation_price", MONEY, nullable=False),
        sa.Column("unrealized_pnl", MONEY, nullable=False),
        sa.Column("funding_paid", MONEY, nullable=False),
        sa.Column("leverage", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("actor_id", "symbol", name="uq_paper_position_actor_symbol"),
    )
    op.create_index("ix_paper_positions_actor_id", "paper_positions", ["actor_id"])
    op.create_table(
        "fills",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        sa.Column("price", MONEY, nullable=False),
        sa.Column("quantity", MONEY, nullable=False),
        sa.Column("fee", MONEY, nullable=False),
        sa.Column("filled_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["analysis_runs.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_fills_order_id", "fills", ["order_id"])
    op.create_index("ix_fills_run_id", "fills", ["run_id"])


def downgrade() -> None:
    op.drop_table("fills")
    op.drop_table("paper_positions")
    op.drop_table("paper_accounts")
