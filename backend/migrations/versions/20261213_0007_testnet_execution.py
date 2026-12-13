"""Persist testnet execution controls and venue fill identifiers.

Revision ID: 20261213_0007
Revises: 20261212_0006
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "20261213_0007"
down_revision: str | None = "20261212_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("fills", sa.Column("venue_fill_id", sa.String(256), nullable=True))
    op.create_unique_constraint("uq_fills_venue_fill_id", "fills", ["venue_fill_id"])
    op.create_table(
        "execution_controls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.String(128), nullable=False),
        sa.Column("network", sa.String(16), nullable=False),
        sa.Column("kill_switch_active", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("actor_id", "network", name="uq_execution_control_actor_network"),
    )
    op.create_index("ix_execution_controls_actor_id", "execution_controls", ["actor_id"])


def downgrade() -> None:
    op.drop_table("execution_controls")
    op.drop_constraint("uq_fills_venue_fill_id", "fills", type_="unique")
    op.drop_column("fills", "venue_fill_id")
