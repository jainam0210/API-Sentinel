"""Guards for revision 0005: a run configuration may carry a label.

Everything else is the revision 0004 guard.
"""

from collections.abc import Iterator

from .guards_0004 import TABLES
from .guards_0004 import guards as previous

__all__ = ["TABLES", "guards"]

KEYS = "'engine_versions','allow_unsafe_production')"


def guards(table: str) -> Iterator[str]:
    for statement in previous(table):
        if table == "auth_ref":
            yield statement
            continue
        if statement.count(KEYS) != 1:
            raise RuntimeError("The revision 0001 guard changed")
        yield statement.replace(KEYS, "'engine_versions','allow_unsafe_production','label')")
