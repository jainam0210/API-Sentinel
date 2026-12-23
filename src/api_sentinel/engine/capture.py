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


# Request and response fields the tool measured itself.
MEASURED = frozenset({"status", "size", "body_size", "body_truncated"})


def bounded(data: dict[str, Any]) -> dict[str, Any]:
    clean = {
        key: value
        if key in MEASURED
        else redact(value, private=sensitive(key), numbers=key in ("path", "query", "body"))
        for key, value in data.items()
    }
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


def concealed(key: str, value: Any) -> bool:
    """A masked or sensitive value says nothing about how large the input was."""
    return sensitive(key) or MASK.encode() in encoded(value)


def shrunk(first: RequestRecord, final: RequestRecord) -> bool:
    """Whether the final request is a strictly smaller input than the first failing one.

    A smaller body counts. With a body of the same size, or none, a smaller path, query and
    headers together count. A value concealed on either side is left out of both.
    """
    if first.body_truncated or final.body_truncated:
        return False
    before, after = len(encoded(first.body)), len(encoded(final.body))
    if before != after:
        return after < before
    one = two = 0
    for part in ("path", "query", "headers"):
        old, new = getattr(first, part), getattr(final, part)
        hidden = {k for values in (old, new) for k, v in values.items() if concealed(k, v)}
        one += metrics_of({k: v for k, v in old.items() if k not in hidden})["json_bytes"]
        two += metrics_of({k: v for k, v in new.items() if k not in hidden})["json_bytes"]
    return two < one


def request_size(request: RequestRecord) -> RequestSize:
    """Measure path, query, header and body values as captured, after redaction.

    Secret values are left out, so masking cannot look like a smaller input.
    """

    def public(values: Mapping[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in values.items() if not concealed(key, value)}

    parts = {
        "path": metrics_of(public(request.path)),
        "query": metrics_of(public(request.query)),
        "headers": metrics_of(public(request.headers)),
    }
    # The transport records no body field when it sent none, which storage keeps as an
    # unavailable body_size. Nothing was sent, so there is nothing to measure.
    nothing = request.body is None and (
        request.content_type is None
        or request.body_size == "unavailable"
        or "body" not in request.model_fields_set
    )
    body = (
        {"json_bytes": 0, "nodes": 0, "string_length": 0}
        if nothing and not request.body_truncated
        else captured_metrics(request)
    )
    total: SizeMetrics | Literal["unavailable"] = "unavailable"
    if body != "unavailable":
        total = SizeMetrics(**{k: body[k] + sum(p[k] for p in parts.values()) for k in body})
    return RequestSize.model_validate({**parts, "body": body, "total": total})
