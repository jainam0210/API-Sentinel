"""Stable grouping keys for observations within a project."""

import hashlib
import json
import re
from collections.abc import Sequence

from api_sentinel.security.redact import clean_text

_TOKENS = re.compile(
    r"""(?P<timestamp>\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?\b)"""
    r"""|(?P<uuid>\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b)"""
    r"""|(?P<email>[\w.+-]+@[\w.-]+\.\w+)"""
    r"""|(?P<quoted>"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')"""
    r"""|(?P<number>(?<![\w.])[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[+-]?\d+)?(?!\w))""",
    re.IGNORECASE,
)


def normalize_message(message: str) -> str:
    return " ".join(_TOKENS.sub(lambda match: f"<{match.lastgroup}>", clean_text(message)).split())


def normalize_path(path: str | Sequence[str | int]) -> str | list[str | int]:
    if isinstance(path, str):
        path = re.sub(r"\[\d+\]", "[*]", path)
        return re.sub(r"(?<=/)\d+(?=/| \(|$)", "*", path)
    return ["*" if isinstance(part, int) else part for part in path]


def violation(check_name: str, message: str) -> tuple[str, str]:
    """Split a check message into the schema location it names and the rest."""
    schema_path = message.removeprefix(check_name).strip() if " /" in message else ""
    return schema_path, message.partition(" /")[0]


def fingerprint(
    operation_id: str,
    category: str,
    check_name: str,
    status: int | None,
    schema_path: str | Sequence[str | int],
    message: str,
) -> str:
    key = (
        operation_id,
        category,
        check_name,
        status // 100 if status else None,
        normalize_path(schema_path),
        normalize_message(message),
    )
    return hashlib.sha1(
        json.dumps(key, separators=(",", ":")).encode(), usedforsecurity=False
    ).hexdigest()
