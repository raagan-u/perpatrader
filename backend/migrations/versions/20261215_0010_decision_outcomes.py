"""Persist fixed-horizon scores of past decisions.

Revision ID: 20261215_0010
Revises: 20261215_0009
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261215_0010"
down_revision: str | None = "20261215_0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "decision_outcomes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("symbol", sa.String(12), nullable=False),
        sa.Column("analysis_outcome", sa.String(32), nullable=False),
        sa.Column("evaluator_version", sa.String(32), nullable=False),
        sa.Column("horizon_hours", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(24), nullable=False),
        sa.Column("entry_mark", sa.Numeric(38, 18), nullable=True),
        sa.Column("exit_mark", sa.Numeric(38, 18), nullable=True),
        sa.Column("entry_observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_observed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("gross_bps", sa.Numeric(18, 2), nullable=True),
        sa.Column("fees_bps", sa.Numeric(18, 2), nullable=True),
        sa.Column("funding_bps", sa.Numeric(18, 2), nullable=True),
        sa.Column("net_bps", sa.Numeric(18, 2), nullable=True),
        sa.Column("funding_source", sa.String(24), nullable=True),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "evaluated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["run_id"], ["analysis_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "evaluator_version", name="uq_decision_outcomes_run_version"),
    )
    op.create_index("ix_decision_outcomes_evaluated", "decision_outcomes", ["evaluated_at"])


def downgrade() -> None:
    op.drop_index("ix_decision_outcomes_evaluated", table_name="decision_outcomes")
    op.drop_table("decision_outcomes")
