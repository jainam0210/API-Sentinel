"""Let a custom header reference say that its value is not secret."""

from collections.abc import Callable, Iterator

from alembic import op

from api_sentinel.store.migrations import guards_0001, guards_0004

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def replace(guards: Callable[[str], Iterator[str]]) -> None:
    for table in guards_0001.TABLES:
        for action in ("insert", "update"):
            op.get_bind().exec_driver_sql(f"DROP TRIGGER IF EXISTS guard_{table}_{action}")
        for statement in guards(table):
            op.get_bind().exec_driver_sql(statement)


def upgrade() -> None:
    replace(guards_0004.guards)


def downgrade() -> None:
    # Rows already stored in the new form stay; only later writes are checked.
    replace(guards_0001.guards)
