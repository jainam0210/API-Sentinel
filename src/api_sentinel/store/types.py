"""Bind processors protect both ORM and typed SQLAlchemy Core writes."""

import json
import zlib
from typing import Any

from pydantic import BaseModel
from sqlalchemy import JSON, Dialect, LargeBinary, String
from sqlalchemy.types import TypeDecorator

from api_sentinel.contracts.config import AuthConfig, RunConfig
from api_sentinel.security.redact import clean_text, contains_credential, redact

from .spec_data import spec_data


def validated(value: Any, contract: type[AuthConfig] | type[RunConfig]) -> dict[str, Any]:
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json", by_alias=True)
    if not isinstance(value, dict):
        raise TypeError("Expected a configuration object")
    result = contract.model_validate(value).model_dump(mode="json", by_alias=True)
    # Never silently change a credential, URL, invariant or other config setting.
    if contains_credential(result):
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
