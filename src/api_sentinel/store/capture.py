"""Redact and bound case payloads before persistent capture or export."""

import json
import os
from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import parse_qsl, urlencode

from api_sentinel.contracts.config import AuthConfig
from api_sentinel.contracts.results import CaseRecord
from api_sentinel.security.redact import MASK, credential_scope, redact, sensitive

BODY_BYTES = 64 * 1024


def env_credentials(auth: AuthConfig) -> dict[str, str]:
    if auth.kind == "none":
        return {}
    return {
        name: value
        for name, ref in auth.values.items()
        if ref.startswith("env:") and (value := os.getenv(ref[4:]))
    }


@contextmanager
def run_scope(auth: AuthConfig) -> Iterator[None]:
    resolved = env_credentials(auth)
    values = list(resolved.values())
    if auth.kind == "basic" and {"username", "password"} <= resolved.keys():
        pair = f"{resolved['username']}:{resolved['password']}"
        values.append(b64encode(pair.encode()).decode())
    # Worker and replay integrations may supply session values and refreshed OAuth tokens
    # in an outer credential_scope. The shared redactor combines both scopes.
    with credential_scope(values=values, headers=auth.credential_names()):
        yield


def bounded_payload(payload: dict[str, Any]) -> dict[str, Any]:
    cleaned = redact(payload)
    body = cleaned.get("body")
    content_type = (cleaned.get("content_type") or "").partition(";")[0].strip().casefold()
    if isinstance(body, str) and content_type == "application/x-www-form-urlencoded":
        try:
            fields = parse_qsl(body, keep_blank_values=True, max_num_fields=10_000)
        except ValueError:
            cleaned.update(body=MASK, body_truncated=True)
            return dict(cleaned)
        values = [(redact(key), redact(value, private=sensitive(key))) for key, value in fields]
        if fields != values:
            body = cleaned["body"] = urlencode(values)
    elif isinstance(body, str) and content_type == "multipart/form-data":
        cleaned.update(body=MASK, body_truncated=True)
        return dict(cleaned)
    raw = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    if len(raw.encode()) <= BODY_BYTES:
        return dict(cleaned)
    text = body if isinstance(body, str) else raw
    lo, hi = 0, min(len(text), BODY_BYTES)
    while lo < hi:
        middle = (lo + hi + 1) // 2
        if len(json.dumps(text[:middle], ensure_ascii=False).encode()) <= BODY_BYTES:
            lo = middle
        else:
            hi = middle - 1
    cleaned.update(body=text[:lo], body_truncated=True)
    return dict(cleaned)


def safe_case(case: CaseRecord) -> CaseRecord:
    data = case.model_dump(mode="json")
    kept = {"request", "response", "timestamp"}
    safe = redact({key: value for key, value in data.items() if key not in kept})
    # A short credential could mask digits and make the time unreadable.
    safe["timestamp"] = data["timestamp"]
    # The Cookie container is sensitive because of its values. Keep its keys for coverage.
    safe["request"] = bounded_payload(data["request"])
    safe["response"] = bounded_payload(data["response"]) if case.response else None
    from api_sentinel.engine.capture import captured_metrics, request_size

    if "body" not in case.request.model_fields_set:
        safe["request"].pop("body", None)
    result = CaseRecord.model_validate(safe)
    safe["request"]["body_size"] = captured_metrics(result.request)
    safe["request"]["size"] = request_size(result.request).model_dump()
    return CaseRecord.model_validate(safe)
