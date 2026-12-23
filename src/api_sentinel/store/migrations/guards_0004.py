"""Guards for revision 0004: a custom header reference may state whether it is secret.

Everything else is the frozen revision 0001 guard.
"""

from collections.abc import Iterator

from .guards_0001 import TABLES, reference
from .guards_0001 import guards as strict

__all__ = ["TABLES", "guards"]

VALUES = "OR EXISTS (SELECT 1 FROM json_each(auth,'$.values') AS credential WHERE NOT "
FLAGGED = f"""(
    kind='headers' AND credential.type='object'
    AND NOT EXISTS (SELECT 1 FROM json_each(credential.value) AS part
        WHERE part.key NOT IN ('ref','secret')
            OR (part.key='secret' AND part.type NOT IN ('true','false')))
    AND EXISTS (SELECT 1 FROM json_each(credential.value) AS part
        WHERE part.key='ref' AND {reference("part")})
)"""


def guards(table: str) -> Iterator[str]:
    replaced = f"{VALUES}{reference('credential')})"
    widened = f"{VALUES}({reference('credential')} OR {FLAGGED}))"
    for statement in strict(table):
        if statement.count(replaced) != 1:
            raise RuntimeError("The revision 0001 guard changed")
        yield statement.replace(replaced, widened)
