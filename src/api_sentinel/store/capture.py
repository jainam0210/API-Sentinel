"""Redact and bound case payloads before persistent capture or export."""

import json
from typing import Any
from urllib.parse import parse_qsl, urlencode

from api_sentinel.contracts.results import CaseRecord
from api_sentinel.security.redact import MASK, redact, sensitive

BODY_BYTES = 64 * 1024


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
    safe = redact({key: value for key, value in data.items() if key not in {"request", "response"}})
    # The Cookie container is sensitive because of its values. Keep its keys for coverage.
    safe["request"] = bounded_payload(data["request"])
    safe["response"] = bounded_payload(data["response"]) if case.response else None
    return CaseRecord.model_validate(safe)
