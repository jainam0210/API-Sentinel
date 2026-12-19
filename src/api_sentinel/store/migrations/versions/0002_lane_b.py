"""Persist settings, target snapshots, run ordering and sample outcomes."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("target", sa.Column("archived", sa.Boolean(), nullable=False, server_default="0"))
    op.add_column("run", sa.Column("created_at", sa.DateTime(), nullable=True))
    op.add_column(
        "perf_sample", sa.Column("timeout", sa.Boolean(), nullable=False, server_default="0")
    )
    op.create_table(
        "settings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("retention_runs", sa.Integer(), nullable=False),
        sa.Column("max_concurrent_runs", sa.Integer(), nullable=False),
    )
    op.execute("UPDATE run SET created_at = COALESCE(started_at, finished_at)")


def downgrade() -> None:
    op.drop_table("settings")
    op.drop_column("perf_sample", "timeout")
    op.drop_column("run", "created_at")
    op.drop_column("target", "archived")
