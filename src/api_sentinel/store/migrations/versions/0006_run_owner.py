"""Record which process owns a run and when it last showed it was alive."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # An active run stored before this revision has no owner and counts as abandoned.
    op.add_column("run", sa.Column("owner", sa.String(), nullable=True))
    op.add_column("run", sa.Column("heartbeat", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("run", "heartbeat")
    op.drop_column("run", "owner")
