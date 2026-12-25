"""Redact structured output at the persistence and export boundaries."""

import json
import re
from base64 import b64decode, b64encode
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from enum import Enum
from functools import lru_cache
from html.entities import codepoint2name
from types import UnionType
from typing import Annotated, Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, HttpUrl

REFERENCE = r"^(env:[A-Za-z_][A-Za-z0-9_]*|session:[A-Za-z0-9_-]+)$"
SECRET = re.compile(r"password|secret|token|api[_-]?key", re.IGNORECASE)
MASK = "[REDACTED]"
# Identifiers, digests and version strings the tool itself writes. A short credential can
# occur inside them by chance, and masking one would break the record that refers to it.
WRITTEN = frozenset(
    [
        "id",
        "run_id",
        "group_id",
        "case_id",
        "failure_id",
        "project_id",
        "spec_version_id",
        "spec_id",
        "sequence_id",
        "original_case_id",
        "minimized_case_id",
        "representative_failure_id",
        "first_seen_run",
        "last_seen_run",
        "run_a",
        "run_b",
        "old_version_id",
        "new_version_id",
        "fingerprint",
        "sha256",
        "spec_sha256",
        "environment",
        "engine_versions",
        "oasdiff_version",
        "timestamp",
        "ts",
        "started_at",
        "finished_at",
        "created_at",
    ]
)
# The parts of a captured request or response, where a key is a name the target or the sender chose.
DATA = frozenset({"headers", "cookies", "query", "path", "body"})
# Marks a contract field that holds a piece of a specification, masked by its structure.
SPECIFICATION = "specification"
# A URL has to stay a URL for the record that holds it to load.
HIDDEN_URL = "https://redacted.invalid/"
AUTH_HEADERS = frozenset(
    {"authorization", "proxy-authorization", "cookie", "cookies", "set-cookie", "x-api-key"}
)
_headers: ContextVar[frozenset[str]] = ContextVar("auth_headers", default=AUTH_HEADERS)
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


def always_sensitive(name: str) -> bool:
    """A name that no configuration can declare public."""
    return name.casefold() in AUTH_HEADERS or bool(SECRET.search(name))


def sensitive(name: str) -> bool:
    """Whether a key in data names a secret. A field the tool wrote uses always_sensitive."""
    return name.casefold() in _headers.get() or bool(SECRET.search(name))


@lru_cache(maxsize=256)
def _spellings(secret: str) -> re.Pattern[str]:
    """Match a secret however a target may escape it: in a URL, in HTML or in JSON."""

    def character(char: str) -> str:
        if char.isascii() and char.isalnum():
            return char
        code = ord(char)
        options = [
            "".join(f"%(?i:{byte:02x})" for byte in char.encode("utf-8", "surrogatepass")),
            f"&#0*{code};",
            f"&#[xX]0*(?i:{code:x});",
            re.escape(json.dumps(char)[1:-1]),
        ]
        if name := codepoint2name.get(code, "apos" if char == "'" else None):
            options.append(f"&{name};")
        if code < 0x10000:
            options.append(rf"\\u(?i:{code:04x})")
        if char == "/":
            options.append(r"\\/")
        if char == " ":
            options.append(r"\+")
        return f"(?:{'|'.join([*options, re.escape(char)])})"

    return re.compile("".join(map(character, secret)))


def clean_text(value: str) -> str:
    for secret in _values.get():
        if secret.isascii() and secret.isalnum():
            value = value.replace(secret, MASK)
        else:
            value = _spellings(secret).sub(MASK, value)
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


def redact(value: Any, *, private: bool = False, numbers: bool = False) -> Any:
    """Mask untrusted data. numbers also masks a number that spells a credential."""
    if isinstance(value, dict):
        return {
            clean_text(str(k)): redact(v, private=private or sensitive(str(k)), numbers=numbers)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(v, private=private, numbers=numbers) for v in value]
    if value is None:
        return None
    if private:
        return MASK
    if numbers and isinstance(value, (int, float)) and not isinstance(value, bool):
        return value if clean_text(json.dumps(value)) == json.dumps(value) else MASK
    if isinstance(value, str):
        # Captures can contain a JSON body stored as text.
        if value.lstrip().startswith(("{", "[")):
            try:
                parsed = json.loads(value)
            except (ValueError, RecursionError):
                pass
            else:
                cleaned = redact(parsed, numbers=numbers)
                if cleaned != parsed:
                    return json.dumps(cleaned, ensure_ascii=False)
        return clean_text(value)
    return value


def raw_text(body: str) -> str:
    """The text of a base64 body. Bytes that are not UTF-8 become lone surrogates."""
    return b64decode(body, validate=True).decode(errors="surrogateescape")


def raw_body(text: str) -> str:
    """The base64 form of text from raw_text, with the same bytes wherever it was not masked."""
    try:
        return b64encode(text.encode(errors="surrogateescape")).decode()
    except UnicodeEncodeError:  # Masking rewrote JSON that held an escaped surrogate.
        return b64encode(text.encode(errors="surrogatepass")).decode()


def _kinds(annotation: Any) -> Iterator[Any]:
    """The leaf types an annotation admits, apart from None."""
    origin = get_origin(annotation)
    if origin in (Union, UnionType, list, tuple):
        for item in get_args(annotation):
            yield from _kinds(item)
    elif origin is Annotated:
        yield from _kinds(get_args(annotation)[0])
    elif annotation is not type(None):
        yield origin or annotation


def _enumerated(annotation: Any) -> bool:
    kinds = list(_kinds(annotation))
    return bool(kinds) and all(
        kind is Literal or (isinstance(kind, type) and issubclass(kind, Enum)) for kind in kinds
    )


def redact_record(value: Any) -> Any:
    """The JSON form of a contract record, with only untrusted values masked.

    Field names, times, numbers, enumerated values and the identifiers in WRITTEN are kept,
    so the result still satisfies the contract. Free-form data is masked as redact does.
    A configured header name masks that key in free-form data, never a field of the record.
    """
    if isinstance(value, (list, tuple)):
        return [redact_record(item) for item in value]
    if not isinstance(value, BaseModel):
        return redact(value)
    dumped = value.model_dump(mode="json", by_alias=True)
    result = {}
    for name, field in type(value).model_fields.items():
        key = field.alias or name
        if key not in dumped:
            continue
        item, original = dumped[key], getattr(value, name)
        if (
            item is None
            or name in WRITTEN
            or _enumerated(field.annotation)
            or field.annotation == dict[str, int]  # Counts, under names the tool chose.
        ):
            result[key] = item
        elif HttpUrl in _kinds(field.annotation):
            result[key] = item if clean_text(item) == item else HIDDEN_URL
        elif SPECIFICATION in field.metadata:
            from .spec_data import spec_data

            result[key] = spec_data(item, omit=False)
        elif always_sensitive(name):
            result[key] = redact(item, private=True)
        elif isinstance(original, BaseModel) or (
            isinstance(original, list) and original and isinstance(original[0], BaseModel)
        ):
            result[key] = redact_record(original)
        elif isinstance(original, datetime):
            result[key] = item
        else:
            result[key] = redact(item)
    return result


def redact_fields(value: Any) -> Any:
    """Mask a mapping whose keys the tool wrote, such as an event payload or stored statistics."""
    if isinstance(value, dict):
        return {
            key: item
            if key in WRITTEN
            else redact(item, private=True)
            if always_sensitive(str(key))
            else redact(item)
            if key in DATA
            else redact_fields(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_fields(item) for item in value]
    return redact(value)


def holds_credential(value: Any) -> bool:
    """Whether anything untrusted in a record spells a resolved credential."""
    if isinstance(value, BaseModel):
        return any(
            holds_credential(getattr(value, name))
            if isinstance(getattr(value, name), (BaseModel, list))
            else contains_credential(value.model_dump(mode="json", include={name}).get(name))
            for name, field in type(value).model_fields.items()
            if name not in WRITTEN
            and not _enumerated(field.annotation)
            and not isinstance(getattr(value, name), datetime)
        )
    if isinstance(value, list):
        return any(holds_credential(item) for item in value)
    return contains_credential(value)


def require_safe_options(value: Any, names: Iterable[str] = ()) -> None:
    custom = {n.casefold() for n in names}

    def visit(item: Any) -> None:
        if isinstance(item, dict):
            for key, child in item.items():
                if sensitive(key) or key.casefold() in custom:
                    raise ValueError("Secret fields are forbidden in untyped options")
                visit(child)
        elif isinstance(item, list):
            for child in item:
                visit(child)

    visit(value)
    if redact(value) != value:
        raise ValueError("Credential material is forbidden in options")
