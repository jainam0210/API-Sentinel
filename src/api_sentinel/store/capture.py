"""Redact and bound case payloads before persistent capture or export."""

import json
import os
from base64 import b64encode
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from urllib.parse import parse_qsl, quote_plus, urlencode

from api_sentinel.contracts.config import AuthConfig
from api_sentinel.contracts.results import CaseRecord
from api_sentinel.security.redact import (
    MASK,
    always_sensitive,
    credential_scope,
    raw_body,
    raw_text,
    redact,
    redact_record,
    sensitive,
)

BODY_BYTES = 64 * 1024


def env_credentials(auth: AuthConfig) -> dict[str, str]:
    if auth.kind == "none":
        return {}
    return {
        name: value
        for name, ref in auth.references().items()
        if ref.startswith("env:") and (value := os.getenv(ref[4:]))
    }


@contextmanager
def run_scope(auth: AuthConfig) -> Iterator[None]:
    resolved = env_credentials(auth)
    values = [value for name, value in resolved.items() if auth.is_secret(name)]
    # The encoded pair is secret although the identifier inside it is not.
    if auth.kind == "basic" and {"username", "password"} <= resolved.keys():
        pair = f"{resolved['username']}:{resolved['password']}"
        values.append(b64encode(pair.encode()).decode())
    if auth.kind == "oauth2_cc" and {"client_id", "client_secret"} <= resolved.keys():
        pair = f"{quote_plus(resolved['client_id'])}:{quote_plus(resolved['client_secret'])}"
        values.append(b64encode(pair.encode()).decode())
    # Worker and replay integrations may supply session values and refreshed OAuth tokens
    # in an outer credential_scope. The shared redactor combines both scopes.
    with credential_scope(values=values, headers=auth.secret_names()):
        yield


def conceal(payload: dict[str, Any]) -> None:
    payload.update(body=MASK, body_truncated=True)
    if "body_encoding" in payload:
        payload["body_encoding"] = None


def bounded_payload(payload: dict[str, Any]) -> dict[str, Any]:
    raw = payload.get("body_encoding") == "base64" and isinstance(payload.get("body"), str)
    if raw:
        # Mask the text inside. The bytes around it are kept.
        payload = {**payload, "body": raw_text(payload["body"])}
    cleaned = {
        key: value
        if key in ("status", "size", "body_size", "body_encoding", "body_truncated")
        else redact(value, private=always_sensitive(key), numbers=key in ("path", "query", "body"))
        for key, value in payload.items()
    }
    body = cleaned.get("body")
    content_type = (cleaned.get("content_type") or "").partition(";")[0].strip().casefold()
    if isinstance(body, str) and content_type == "application/x-www-form-urlencoded":
        try:
            fields = parse_qsl(
                body, keep_blank_values=True, max_num_fields=10_000, errors="surrogateescape"
            )
        except ValueError:
            conceal(cleaned)
            return dict(cleaned)
        values = [(redact(key), redact(value, private=sensitive(key))) for key, value in fields]
        if fields != values:
            body = cleaned["body"] = urlencode(values, errors="surrogateescape")
    elif isinstance(body, str) and content_type == "multipart/form-data":
        conceal(cleaned)
        return dict(cleaned)
    if raw:
        if len(encoded := raw_body(str(body))) + 2 <= BODY_BYTES:
            cleaned["body"] = encoded
            return dict(cleaned)
        body = str(body).encode(errors="surrogatepass").decode(errors="replace")
    whole = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    if not raw and len(whole.encode()) <= BODY_BYTES:
        return dict(cleaned)
    text = body if isinstance(body, str) else whole
    lo, hi = 0, min(len(text), BODY_BYTES)
    while lo < hi:
        middle = (lo + hi + 1) // 2
        if len(json.dumps(text[:middle], ensure_ascii=False).encode()) <= BODY_BYTES:
            lo = middle
        else:
            hi = middle - 1
    cleaned.update(body=text[:lo], body_truncated=True)
    if "body_encoding" in cleaned:
        cleaned["body_encoding"] = None
    return dict(cleaned)


def safe_case(case: CaseRecord) -> CaseRecord:
    data = case.model_dump(mode="json")
    safe = redact_record(case)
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
