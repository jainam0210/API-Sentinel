"""Allow a run label and keep why a failure was or was not minimised."""

from collections.abc import Callable, Iterator

import sqlalchemy as sa
from alembic import op

from api_sentinel.store.migrations import guards_0004, guards_0005

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def replace(guards: Callable[[str], Iterator[str]]) -> None:
    for table in guards_0004.TABLES:
        for action in ("insert", "update"):
            op.get_bind().exec_driver_sql(f"DROP TRIGGER IF EXISTS guard_{table}_{action}")
        for statement in guards(table):
            op.get_bind().exec_driver_sql(statement)


def upgrade() -> None:
    # Failures stored before this revision keep NULL: the reason was not recorded.
    op.add_column("failure", sa.Column("minimization_reason", sa.String(), nullable=True))
    replace(guards_0005.guards)


def downgrade() -> None:
    # Rows already stored with a label stay; only later writes are checked.
    replace(guards_0004.guards)
    op.drop_column("failure", "minimization_reason")
