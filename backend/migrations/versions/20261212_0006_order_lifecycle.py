"""Persist paper order lifecycle and protection metadata.

Revision ID: 20261212_0006
Revises: 20261211_0005
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261212_0006"
down_revision: str | None = "20261211_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None
MONEY = sa.Numeric(38, 18)


def upgrade() -> None:
    op.add_column("orders", sa.Column("parent_order_id", sa.Uuid(), nullable=True))
    op.add_column(
        "orders", sa.Column("actor_id", sa.String(128), server_default="system", nullable=False)
    )
    op.add_column(
        "orders", sa.Column("network", sa.String(16), server_default="PAPER", nullable=False)
    )
    op.add_column(
        "orders", sa.Column("requested_quantity", MONEY, server_default="0", nullable=False)
    )
    op.add_column("orders", sa.Column("filled_quantity", MONEY, server_default="0", nullable=False))
    op.add_column("orders", sa.Column("average_fill_price", MONEY, nullable=True))
    op.add_column("orders", sa.Column("trigger_price", MONEY, nullable=True))
    op.add_column(
        "orders",
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_foreign_key(
        "fk_orders_parent_order_id",
        "orders",
        "orders",
        ["parent_order_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_orders_parent_order_id", "orders", ["parent_order_id"])
    op.create_index("ix_orders_actor_id", "orders", ["actor_id"])
    op.alter_column("orders", "actor_id", server_default=None)
    op.alter_column("orders", "network", server_default=None)
    op.alter_column("orders", "requested_quantity", server_default=None)
    op.alter_column("orders", "filled_quantity", server_default=None)

    op.create_table(
        "order_transitions",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("order_id", sa.Uuid(), nullable=False),
        sa.Column("from_state", sa.String(32), nullable=True),
        sa.Column("to_state", sa.String(32), nullable=False),
        sa.Column("reason", sa.String(128), nullable=False),
        sa.Column(
            "payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False, server_default="{}"
        ),
        sa.Column(
            "occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["order_id"], ["orders.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_order_transitions_order_id_id", "order_transitions", ["order_id", "id"])


def downgrade() -> None:
    op.drop_table("order_transitions")
    op.drop_index("ix_orders_actor_id", table_name="orders")
    op.drop_index("ix_orders_parent_order_id", table_name="orders")
    op.drop_constraint("fk_orders_parent_order_id", "orders", type_="foreignkey")
    for column in (
        "updated_at",
        "trigger_price",
        "average_fill_price",
        "filled_quantity",
        "requested_quantity",
        "network",
        "actor_id",
        "parent_order_id",
    ):
        op.drop_column("orders", column)
