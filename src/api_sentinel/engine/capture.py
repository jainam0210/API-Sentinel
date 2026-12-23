"""Convert wire observations to bounded, redacted contracts before any sink call."""

import json
from collections.abc import Mapping
from typing import Any, Literal

from api_sentinel.contracts.results import RequestRecord, RequestSize, SizeMetrics
from api_sentinel.security.redact import MASK, redact, sensitive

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


def metrics_of(values: dict[str, Any]) -> dict[str, int]:
    return metrics(values) if values else {"json_bytes": 0, "nodes": 0, "string_length": 0}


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


def request_size(request: RequestRecord) -> RequestSize:
    """Measure path, query, header and body values as captured, after redaction.

    Secret values are left out, so masking cannot look like a smaller input.
    """

    def public(values: Mapping[str, Any]) -> dict[str, Any]:
        return {
            key: value
            for key, value in values.items()
            if not sensitive(key) and MASK.encode() not in encoded(value)
        }

    parts = {
        "path": metrics_of(public(request.path)),
        "query": metrics_of(public(request.query)),
        "headers": metrics_of(public(request.headers)),
    }
    body = captured_metrics(request)
    if body != "unavailable" and request.body is None and request.content_type is None:
        body = dict.fromkeys(body, 0)  # Nothing was sent.
    total: SizeMetrics | Literal["unavailable"] = "unavailable"
    if body != "unavailable":
        total = SizeMetrics(**{k: body[k] + sum(p[k] for p in parts.values()) for k in body})
    return RequestSize.model_validate({**parts, "body": body, "total": total})
