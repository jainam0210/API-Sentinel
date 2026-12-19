"""Convert wire observations to bounded, redacted contracts before any sink call."""

import json
from typing import Any, Literal

from api_sentinel.contracts.results import RequestRecord
from api_sentinel.security.redact import redact, sensitive

CAP = 65536


def encoded(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def metrics(body: Any) -> dict[str, int]:
    nodes = length = 0
    stack = [body]
    while stack:
        value = stack.pop()
        nodes += 1
        if isinstance(value, dict):
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
        elif isinstance(value, str):
            length += len(value)
    return {"json_bytes": len(encoded(body)), "nodes": nodes, "string_length": length}


def decode(body: bytes) -> Any:
    if not body:
        return None
    try:
        return json.loads(body)
    except (ValueError, RecursionError):
        return body.decode(errors="replace")


def bounded(data: dict[str, Any]) -> dict[str, Any]:
    clean = {key: redact(value, private=sensitive(key)) for key, value in data.items()}
    if clean.get("body_truncated") or len(encoded(clean["body"])) > CAP:
        # Partial JSON could expose a fragment of a secret or be mistaken for replay data.
        clean.update(body=None, body_truncated=True)
    return clean


def captured_metrics(request: RequestRecord) -> dict[str, int] | Literal["unavailable"]:
    if (
        request.body_truncated
        or "body" not in request.model_fields_set
        or (request.body is None and request.body_size == "unavailable")
    ):
        return "unavailable"
    return metrics(request.body)
