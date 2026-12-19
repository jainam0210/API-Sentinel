import http.client
from time import monotonic
from typing import Any
from uuid import uuid4

import requests
from schemathesis import GenerationMode
from schemathesis.core.transport import Response

from api_sentinel.contracts import CaseRecord, CheckResult, Operation, RunConfig
from api_sentinel.security.fetch import FORBIDDEN, exchange
from api_sentinel.security.redact import credential_scope, redact
from api_sentinel.security.targets import Pin, selected

from .auth import Credentials
from .capture import bounded, decode
from .checks import check
from .phases.generate import Case


def check_arrays(value: Any, limit: int) -> None:
    if isinstance(value, list):
        if len(value) > min(10000, limit):
            raise ValueError("Oversized array")
        for item in value:
            check_arrays(item, limit)
    elif isinstance(value, dict):
        for item in value.values():
            check_arrays(item, limit)


class Transport:
    def __init__(self, config: RunConfig, pin: Pin, credentials: Credentials, run_id: str):
        self.config = config
        self.pin = pin
        self.credentials = credentials
        self.run_id = run_id

    def send(self, case: Case, op: Operation, phase: str) -> CaseRecord:
        config = self.config
        credentials = self.credentials
        limits = config.limits
        if (
            case.method.upper() != op.method
            or case.path != op.path
            or not selected(config, op.operation_id, op.method, op.path, op.tags)
        ):
            raise ValueError("Operation outside selection")
        check_arrays(case.body, limits.max_request_bytes)
        if any(k.lower() in FORBIDDEN for k in case.headers or {}):
            raise ValueError("Reserved header")
        kwargs = case.as_transport_kwargs(base_url=str(config.target.base_url))
        # Schemathesis defaults are removed. HTTP framing is controlled by http.client.
        headers = {
            k: v
            for k, v in kwargs.pop("headers").items()
            if k.lower() not in FORBIDDEN | {"x-schemathesis-testcaseid"}
        }
        query = dict(kwargs.pop("params") or {})
        cookies = dict(kwargs.pop("cookies") or {})
        anonymous = bool(op.security and all(op.security) and config.auth.kind == "none")
        if anonymous:
            # Remove generated credentials for the anonymous contract check.
            for location, name in self.anonymous_fields:
                dest = {"header": headers, "query": query, "cookie": cookies}[location]
                for key in list(dest):
                    if key.lower() == name.lower():
                        del dest[key]
        negative = case.generation_mode == GenerationMode.NEGATIVE
        request: dict[str, Any] = {
            "method": op.method,
            "path_template": op.path,
            "path": case.path_parameters or {},
            "query": query,
            "headers": headers,
            "cookies": cookies,
            "body": None,
        }
        response = None
        start = monotonic()
        elapsed = 0.0
        try:
            for retry in (False, True):
                credentials.apply(headers, query, cookies, retry=retry)
                prepared = requests.Request(
                    **kwargs, params=query, headers=headers, cookies=cookies
                ).prepare()
                body = prepared.body or b""
                if isinstance(body, str):
                    body = body.encode()
                if not isinstance(body, bytes):
                    raise TypeError("Unsupported request body")
                fields = {
                    k: str(v) for k, v in prepared.headers.items() if k.lower() != "content-length"
                }
                request.update(body=decode(body), content_type=prepared.headers.get("Content-Type"))
                timeout = credentials.budget.acquire()
                start = monotonic()
                reply = exchange(
                    self.pin,
                    str(prepared.url),
                    op.method,
                    fields,
                    body,
                    timeout,
                    limits.max_response_bytes,
                    limits.max_request_bytes,
                )
                elapsed = monotonic() - start
                if reply.status != 401 or config.auth.kind != "oauth2_cc":
                    break
            response = {
                "status": reply.status,
                "headers": {k: ", ".join(v) for k, v in reply.headers.items()},
                "body": decode(reply.content) if not reply.truncated else None,
                "body_truncated": reply.truncated,
                "size": len(reply.content),
                "content_type": reply.headers.get("content-type", [None])[0],
            }
            wire = Response(
                reply.status,
                reply.headers,
                reply.content,
                prepared,
                elapsed,
                True,
                stream_cut_short=reply.truncated,
            )
            results = check(
                case,
                wire,
                config.checks,
                request,
                response,
                negative=negative,
                anonymous=anonymous,
                operation_id=op.operation_id,
            )
        except (OSError, http.client.HTTPException) as exc:
            elapsed = monotonic() - start
            results = [
                CheckResult(
                    name="environment",
                    result="fail",
                    message="timeout" if isinstance(exc, TimeoutError) else "connection_error",
                )
            ]
        with credential_scope(values=credentials.masks(), headers=config.auth.credential_names()):
            return CaseRecord.model_validate(
                {
                    "id": uuid4().hex,
                    "run_id": self.run_id,
                    "operation_id": op.operation_id,
                    "phase": phase,
                    "kind": "positive" if phase == "examples" else phase,
                    "request": bounded(request),
                    "response": bounded(response) if response else None,
                    "elapsed_ms": elapsed * 1000,
                    "checks": redact([r.model_dump() for r in results]),
                }
            )

    anonymous_fields: tuple[tuple[str, str], ...] = (
        ("header", "Authorization"),
        ("header", "Cookie"),
    )
