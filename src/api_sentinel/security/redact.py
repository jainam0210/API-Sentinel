"""Redact structured output at the persistence and export boundaries."""

import json
import re
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

REFERENCE = r"^(env:[A-Za-z_][A-Za-z0-9_]*|session:[A-Za-z0-9_-]+)$"
SECRET = re.compile(r"password|secret|token|api[_-]?key", re.IGNORECASE)
MASK = "[REDACTED]"
_headers: ContextVar[frozenset[str]] = ContextVar(
    "auth_headers",
    default=frozenset(
        {"authorization", "proxy-authorization", "cookie", "cookies", "set-cookie", "x-api-key"}
    ),
)
_values: ContextVar[tuple[str, ...]] = ContextVar("credential_values", default=())


@contextmanager
def credential_scope(*, values: Iterable[str] = (), headers: Iterable[str] = ()) -> Iterator[None]:
    """Supply resolved values only for the current worker/request lifetime."""
    names = _headers.set(_headers.get().union(h.casefold() for h in headers))
    secrets = _values.set(
        tuple(sorted(set(_values.get()).union(v for v in values if v), key=len, reverse=True))
    )
    try:
        yield
    finally:
        _values.reset(secrets)
        _headers.reset(names)


def sensitive(name: str) -> bool:
    return name.casefold() in _headers.get() or bool(SECRET.search(name))


def reference(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(REFERENCE, value) is not None


def clean_text(value: str) -> str:
    if reference(value) and value not in _values.get():
        return value
    for secret in _values.get():
        value = value.replace(secret, MASK)
    return value


def contains_credential(value: Any) -> bool:
    """Compare before JSON encoding so escaped characters cannot hide credentials."""
    if not _values.get():
        return False
    if isinstance(value, dict):
        return any(contains_credential(k) or contains_credential(v) for k, v in value.items())
    if isinstance(value, list):
        return any(contains_credential(v) for v in value)
    return isinstance(value, str) and clean_text(value) != value


def redact(value: Any, *, private: bool = False) -> Any:
    if reference(value) and value not in _values.get():
        return value
    if isinstance(value, dict):
        return {
            clean_text(str(k)): redact(v, private=private or sensitive(str(k)))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(v, private=private) for v in value]
    if value is None:
        return None
    if private:
        return MASK
    if isinstance(value, str):
        # Captures can contain a JSON body stored as text.
        if value.lstrip().startswith(("{", "[")):
            try:
                parsed = json.loads(value)
            except (ValueError, RecursionError):
                pass
            else:
                cleaned = redact(parsed)
                if cleaned != parsed:
                    return json.dumps(cleaned, ensure_ascii=False)
        return clean_text(value)
    return value


def require_safe_options(value: Any, names: Iterable[str] = ()) -> None:
    custom = {n.casefold() for n in names}

    def visit(item: Any) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                if (sensitive(key) or key.casefold() in custom) and not reference(child):
                    raise ValueError("Secret fields require credential references")
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    if redact(value) != value:
        raise ValueError("Credential material is forbidden in options")
