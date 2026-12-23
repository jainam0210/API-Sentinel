"""Keep when each captured request, and so each failure, happened."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Rows written before this revision keep NULL: their time was not recorded.
    op.add_column("case_record", sa.Column("timestamp", sa.DateTime(), nullable=True))
    op.add_column("failure", sa.Column("timestamp", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("failure", "timestamp")
    op.drop_column("case_record", "timestamp")
