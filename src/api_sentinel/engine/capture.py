"""Convert wire observations to bounded, redacted contracts before any sink call."""

import json
from collections.abc import Mapping
from typing import Any, Literal

from api_sentinel.contracts.results import CaseRecord, RequestRecord, RequestSize, SizeMetrics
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


def is_json(content_type: str | None) -> bool:
    media = (content_type or "").partition(";")[0].strip().lower()
    return media.endswith(("/json", "+json"))


def decode_request(body: bytes, content_type: str | None) -> Any:
    """Read a request body so that it can be sent again as the same bytes.

    Text such as 1.50 or "a" is not a JSON scalar under another media type. Objects and arrays
    are always parsed, because their secret fields are masked by name.
    """
    value = decode(body)
    if isinstance(value, (dict, list)) or not content_type or is_json(content_type):
        return value
    return body.decode(errors="replace") if body else None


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


def sent_body(request: RequestRecord) -> bool:
    """Whether the request had a body. JSON null is a body, and an absent one is not.

    The transport records no body field when it sent none, which storage keeps as an
    unavailable body_size.
    """
    if request.body is not None or request.body_truncated:
        return True
    return not (
        request.content_type is None
        or request.body_size == "unavailable"
        or "body" not in request.model_fields_set
    )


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
    before, after = [len(encoded(r.body)) if sent_body(r) else 0 for r in (first, final)]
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
    body = (
        {"json_bytes": 0, "nodes": 0, "string_length": 0}
        if not sent_body(request)
        else captured_metrics(request)
    )
    total: SizeMetrics | Literal["unavailable"] = "unavailable"
    if body != "unavailable":
        total = SizeMetrics(**{k: body[k] + sum(p[k] for p in parts.values()) for k in body})
    return RequestSize.model_validate({**parts, "body": body, "total": total})


def is_step(case: CaseRecord) -> bool:
    """Whether a case is a numbered step. An ownership read names its sequence but is not one."""
    return case.sequence_id is not None and case.step_index is not None
