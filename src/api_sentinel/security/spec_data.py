"""Mask sample values inside an OpenAPI document and leave its structure alone.

A path, component or property may be called "token" without holding one. Only example,
examples and default carry values, so only they are masked (D-log-64).
"""

from typing import Any
from urllib.parse import urlsplit

from .redact import MASK, clean_text, redact, sensitive

# Maps from a name to a definition. A field-like name says what its samples hold.
_FIELDS = frozenset(
    {
        "$defs",
        "definitions",
        "dependentSchemas",
        "headers",
        "parameters",
        "patternProperties",
        "properties",
        "requestBodies",
        "schemas",
        "securityDefinitions",
        "securitySchemes",
        "variables",
    }
)
# Maps whose names are addresses or labels, which say nothing about the values below them.
_PLACES = frozenset(
    {
        "callbacks",
        "content",
        "encoding",
        "links",
        "pathItems",
        "paths",
        "responses",
        "webhooks",
        "x-sentinel-files",
    }
)
_VERBATIM = frozenset(
    {
        "$ref",
        "const",
        "dependentRequired",
        "enum",
        "format",
        "mapping",
        "pattern",
        "required",
        "scopes",
        "security",
        "type",
    }
)
_SAMPLES = ("example", "default")
_OAUTH_URLS = frozenset({"tokenUrl", "refreshUrl"})
_EXAMPLE_OBJECT = frozenset({"summary", "description", "value", "externalValue", "$ref"})


def _verbatim(value: Any) -> Any:
    """The same data with only configured credential values masked."""
    if isinstance(value, dict):
        return {clean_text(str(key)): _verbatim(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_verbatim(item) for item in value]
    return clean_text(value) if isinstance(value, str) else value


def _accepts_mask(schema: dict[str, Any]) -> bool:
    """Whether the mask is itself a value this schema allows."""
    kind = schema.get("type", "string")
    return (
        ("string" in kind if isinstance(kind, list) else kind == "string")
        and not schema.keys() & {"enum", "const", "pattern", "format"}
        and schema.get("maxLength", len(MASK)) >= len(MASK)
    )


def _listed(value: Any, schema: dict[str, Any]) -> bool:
    """A flag, or a value the document already publishes as allowed, is not a secret."""
    allowed = [*(schema.get("enum") or []), *([schema["const"]] if "const" in schema else [])]
    return value is None or isinstance(value, bool) or value in allowed


def _examples(value: dict[str, Any], private: bool) -> dict[str, Any]:
    result = {}
    for key, entry in value.items():
        hidden = private or sensitive(str(key))
        if isinstance(entry, dict) and entry and entry.keys() <= _EXAMPLE_OBJECT:
            result[clean_text(str(key))] = {
                name: redact(item, private=hidden) if name == "value" else _verbatim(item)
                for name, item in entry.items()
            }
        else:
            result[clean_text(str(key))] = redact(entry, private=hidden)
    return result


def spec_data(value: Any, *, private: bool = False, omit: bool = True) -> Any:
    """Mask the samples of a document, or of a fragment of one.

    omit leaves out a masked sample that its own schema would refuse. A stored copy needs
    that, so a worker never sends the mask as valid input. A report shows the mask instead.
    """
    if isinstance(value, list):
        return [spec_data(item, private=private, omit=omit) for item in value]
    if not isinstance(value, dict):
        return _verbatim(value)
    named = value.get("name")
    private = private or isinstance(named, str) and sensitive(named)
    inner = value.get("schema")
    schema = inner if isinstance(inner, dict) else value
    result: dict[str, Any] = {}
    for key, child in value.items():
        name = str(key)
        safe = clean_text(name)
        if name in _VERBATIM:
            result[safe] = _verbatim(child)
        elif name in _SAMPLES or (name == "examples" and isinstance(child, list)):
            samples = child if name == "examples" else [child]
            if private and not all(_listed(item, schema) for item in samples):
                if omit and not _accepts_mask(schema):
                    continue
                result[safe] = redact(child, private=True)
            else:
                result[safe] = redact(child)
        elif name == "examples" and isinstance(child, dict):
            result[safe] = _examples(child, private)
        elif name in _FIELDS and isinstance(child, dict):
            result[safe] = {
                clean_text(str(member)): spec_data(
                    item, private=private or sensitive(str(member)), omit=omit
                )
                for member, item in child.items()
            }
        elif name in _PLACES and isinstance(child, dict):
            result[safe] = {
                clean_text(str(member)): spec_data(item, private=private, omit=omit)
                for member, item in child.items()
            }
        elif name in _OAUTH_URLS and isinstance(child, str):
            parts = urlsplit(child)
            hidden = parts.username or parts.password or parts.query
            result[safe] = MASK if hidden else clean_text(child)
        elif name.startswith("x-"):
            result[safe] = redact(child, private=private or sensitive(name))
        elif sensitive(name) and not _structured(child):
            result[safe] = redact(child, private=True)
        else:
            result[safe] = spec_data(child, private=private or sensitive(name), omit=omit)
    return result


def _structured(value: Any) -> bool:
    """A definition, as opposed to a bare value under a name OpenAPI does not define."""
    return isinstance(value, dict) or (
        isinstance(value, list) and any(isinstance(item, (dict, list)) for item in value)
    )
