"""Bind processors protect both ORM and typed SQLAlchemy Core writes."""

import json
import zlib
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ValidationError
from sqlalchemy import JSON, DateTime, Dialect, LargeBinary, String
from sqlalchemy.types import TypeDecorator

from api_sentinel.contracts.config import AuthConfig, RunConfig
from api_sentinel.security.redact import (
    clean_text,
    holds_credential,
    redact,
    redact_fields,
    redact_record,
)

from .spec_data import spec_data


def validated(value: Any, contract: type[AuthConfig] | type[RunConfig]) -> dict[str, Any]:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json", by_alias=True)
    if not isinstance(value, dict):
        raise TypeError("Expected a configuration object")
    record = contract.model_validate(value)
    result = record.model_dump(mode="json", by_alias=True)
    # Never silently change a credential, URL, invariant or other config setting.
    if holds_credential(record):
        raise ValueError("Resolved credentials cannot be stored")
    return result


class SafeJSON(TypeDecorator[Any]):
    impl = JSON
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        return redact(value)


class SpecJSON(TypeDecorator[Any]):
    impl = JSON
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        return spec_data(value)


class SecurityJSON(TypeDecorator[Any]):
    """Security requirements: scheme names and scopes, never credentials."""

    impl = JSON
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        return spec_data({"security": value})["security"]


class AuthJSON(TypeDecorator[Any]):
    impl = JSON
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        return validated(value, AuthConfig)


class RunJSON(TypeDecorator[Any]):
    impl = JSON
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        return validated(value, RunConfig)


class SafeText(TypeDecorator[str]):
    impl = String
    cache_ok = True

    def process_bind_param(self, value: str | None, dialect: Dialect) -> str | None:
        return clean_text(value) if value else value


class FieldJSON(TypeDecorator[Any]):
    """A mapping with keys the tool wrote: statistics, versions and event payloads."""

    impl = JSON
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        return redact_fields(value)


class RecordJSON(TypeDecorator[Any]):
    """A comparison or spec diff, masked through its contract."""

    impl = JSON
    cache_ok = True

    def __init__(self, contract: type[BaseModel]):
        super().__init__()
        self.contract = contract

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        try:
            record = self.contract.model_validate(value)
        except ValidationError:
            return redact(value)  # Anything that is not such a record is masked throughout.
        return redact_record(record)


class RowJSON(RecordJSON):
    """One captured record, or a list of them, masked through its contract."""

    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> Any:
        if value is None:
            return None
        if isinstance(value, list):
            return [self.process_bind_param(item, dialect) for item in value]
        safe = super().process_bind_param(value, dialect)
        # Store the fields that were given. An absent body differs from a null one.
        return {key: safe[key] for key in value if key in safe}


class CompressedSpec(TypeDecorator[bytes]):
    impl = LargeBinary
    cache_ok = True

    def process_bind_param(self, value: bytes | None, dialect: Dialect) -> bytes | None:
        if value is None:
            return None
        original = json.loads(value)
        is_spec = isinstance(original, dict) and ("openapi" in original or "swagger" in original)
        safe = spec_data(original) if is_spec else redact(original)
        if safe != original:
            value = json.dumps(safe, ensure_ascii=False).encode()
        return zlib.compress(value)

    def process_result_value(self, value: bytes | None, dialect: Dialect) -> bytes | None:
        return zlib.decompress(value) if value is not None else None


class UTCDateTime(TypeDecorator[datetime]):
    """SQLite drops the zone. Contracts require it back."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return value.astimezone(UTC).replace(tzinfo=None) if value else None

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        return value.replace(tzinfo=UTC) if value else None
