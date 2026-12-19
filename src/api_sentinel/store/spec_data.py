"""Redact data embedded in OpenAPI without rewriting schema declarations."""

from typing import Any
from urllib.parse import urlsplit

from api_sentinel.security.redact import MASK, clean_text, redact, sensitive

_DECLARATIONS = {
    "$defs",
    "definitions",
    "properties",
    "patternProperties",
    "dependentSchemas",
    "schemas",
    "securitySchemes",
    "securityDefinitions",
    "headers",
}
_VALUE_KEYS = {"example", "examples", "default", "const", "enum", "value"}
_OAUTH_URLS = {"tokenUrl", "refreshUrl"}


def spec_data(value: Any, *, private: bool = False) -> Any:
    if isinstance(value, list):
        return [spec_data(item, private=private) for item in value]
    if not isinstance(value, dict):
        return redact(value, private=private)
    result: dict[str, Any] = {}
    named = value.get("name")
    private = private or isinstance(named, str) and sensitive(named)
    for key, child in value.items():
        name = str(key)
        safe_name = clean_text(name)
        if name in _DECLARATIONS and isinstance(child, dict):
            result[safe_name] = {
                clean_text(str(member)): spec_data(schema, private=sensitive(str(member)))
                for member, schema in child.items()
            }
        elif name in _VALUE_KEYS:
            result[safe_name] = redact(child, private=private)
        elif name in _OAUTH_URLS and isinstance(child, str):
            parts = urlsplit(child)
            result[safe_name] = (
                MASK if parts.username or parts.password or parts.query else clean_text(child)
            )
        elif sensitive(name):
            result[safe_name] = redact(child, private=True)
        else:
            result[safe_name] = spec_data(child)
    return result
