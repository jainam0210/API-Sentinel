import http.client
from collections.abc import Mapping
from datetime import UTC, datetime
from threading import BoundedSemaphore, Lock
from time import monotonic
from typing import Any
from uuid import uuid4

import requests
from schemathesis import GenerationMode
from schemathesis.core.transport import Response

from api_sentinel.contracts import CaseRecord, CheckResult, Operation, RunConfig
from api_sentinel.security.fetch import FORBIDDEN, ConnectFailed, exchange
from api_sentinel.security.redact import credential_scope, redact, redact_record
from api_sentinel.security.targets import Pin, selected

from .auth import Credentials
from .capture import bounded, decode, decode_request
from .checks import check
from .phases.generate import Case
from .plugins import Plugin, evaluate


def credentials_repaired(case: Case, written: set[tuple[str, str]]) -> bool:
    """Whether the configured credentials replaced something a negative case had broken.

    What stays broken may be harmless alone, such as an extra query parameter. Other
    cases break those parts without touching the credentials.
    """
    meta = case.meta
    if meta is None:
        return False
    data: Any = meta.phase.data
    broken = {
        (item.parameter_location, item.parameter)
        for item in (getattr(data, "mutations", None) or [data])
    }
    return any(
        location is not None and name and (location.value, name.lower()) in written
        for location, name in broken
    )


def satisfies(
    requirements: list[dict[str, Any]],
    schemes: Mapping[str, Any],
    written: set[tuple[str, str]],
) -> bool:
    """Whether the credentials just applied meet one of the operation's security requirements."""

    def field(name: str) -> tuple[str, str]:
        scheme = schemes.get(name) or {}
        if scheme.get("type") == "apiKey":
            return str(scheme.get("in")), str(scheme.get("name")).lower()
        return "header", "authorization"

    return any(item and all(field(name) in written for name in item) for item in requirements)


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
    def __init__(
        self,
        config: RunConfig,
        pin: Pin,
        credentials: Credentials,
        run_id: str,
        plugins: tuple[Plugin, ...] = (),
    ):
        self.slots = BoundedSemaphore(config.limits.concurrency)
        self.auth_lock = Lock()
        self.anonymous_fields += tuple(
            (config.auth.location or "header", name) for name in config.auth.credential_names()
        )
        self.plugins = plugins
        self.config = config
        self.pin = pin
        self.credentials = credentials
        self.run_id = run_id
        self.stateful_response: Response | None = None
        # Set once a connection to the target has been made. Until then a failure to connect
        # means no request can reach it, so the run stops.
        self.connected = False
        self.unreachable = False
        self.schemes: Mapping[str, Any] = {}

    def send(
        self,
        case: Case,
        op: Operation,
        phase: str,
        *,
        probe: bool = False,
        negative_input: bool = False,
        judged: bool = True,
    ) -> CaseRecord:
        with self.slots:
            return self._send(
                case, op, phase, probe=probe, negative_input=negative_input, judged=judged
            )

    def _send(
        self,
        case: Case,
        op: Operation,
        phase: str,
        *,
        probe: bool,
        negative_input: bool,
        judged: bool,
    ) -> CaseRecord:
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
        anonymous = probe or bool(op.security and all(op.security) and config.auth.kind == "none")
        if anonymous:
            # Remove generated credentials for the anonymous contract check.
            for location, name in self.anonymous_fields:
                dest = {"header": headers, "query": query, "cookie": cookies}[location]
                for key in list(dest):
                    if key.lower() == name.lower():
                        del dest[key]
        negative = negative_input or case.generation_mode == GenerationMode.NEGATIVE
        request: dict[str, Any] = {
            "method": op.method,
            "path_template": op.path,
            "path": case.path_parameters or {},
            "query": query,
            "headers": headers,
            "cookies": cookies,
            "body": None,
        }
        has_body = False
        authenticated = False
        response = None
        start = monotonic()
        sent_at = datetime.now(UTC)  # Replaced when a request reaches the wire.
        elapsed = 0.0
        try:
            for retry in (False, True):
                if not anonymous:
                    sent = {"header": headers, "query": query, "cookie": cookies}
                    before = {location: dict(values) for location, values in sent.items()}
                    with self.auth_lock:
                        credentials.apply(headers, query, cookies, retry=retry)
                    if not retry:
                        written = {
                            (location, key.lower())
                            for location, values in sent.items()
                            for key, value in values.items()
                            if before[location].get(key) != value
                        }
                        authenticated = satisfies(op.security, self.schemes, written)
                        if negative:
                            judged = judged and not credentials_repaired(case, written)
                prepared = requests.Request(
                    **kwargs, params=query, headers=headers, cookies=cookies
                ).prepare()
                body = prepared.body or b""
                if isinstance(body, str):
                    body = body.encode()
                if not isinstance(body, bytes):
                    raise TypeError("Unsupported request body")
                has_body = bool(body)
                fields = {
                    k: str(v) for k, v in prepared.headers.items() if k.lower() != "content-length"
                }
                sent_type = prepared.headers.get("Content-Type")
                content_type = str(sent_type) if sent_type is not None else None
                request.update(body=decode_request(body, content_type), content_type=content_type)
                timeout = credentials.budget.acquire()
                sent_at = datetime.now(UTC)
                start = monotonic()
                try:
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
                except ConnectFailed:
                    if not self.connected:
                        self.unreachable = True
                        credentials.budget.stop("unreachable")
                    raise
                except (OSError, http.client.HTTPException):
                    self.connected = True
                    raise
                self.connected = True
                elapsed = monotonic() - start
                if anonymous or reply.status != 401 or config.auth.kind != "oauth2_cc":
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
            if phase == "stateful":
                self.stateful_response = wire
            results = check(
                case,
                wire,
                config.checks,
                request,
                response,
                negative=negative,
                anonymous=anonymous,
                operation_id=op.operation_id,
                probe=probe,
                judged=judged,
                authenticated=authenticated,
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
        with self.auth_lock:
            masks = credentials.masks()
        with credential_scope(values=masks, headers=config.auth.secret_names()):
            if response and not probe:
                results.extend(evaluate(plugin, request, response) for plugin in self.plugins)
            captured = bounded(request)
            if not has_body and not captured.get("body_truncated"):
                captured.pop("body")
            return CaseRecord.model_validate(
                {
                    "id": uuid4().hex,
                    "run_id": self.run_id,
                    "operation_id": op.operation_id,
                    "phase": phase,
                    "kind": "positive" if phase == "examples" else phase,
                    "request": captured,
                    "response": bounded(response) if response else None,
                    "elapsed_ms": elapsed * 1000,
                    "timestamp": sent_at,
                    "checks": [
                        {
                            "result": result.result,
                            "name": redact(result.name),
                            "message": redact(result.message),
                            # Lane DATA adds the field. At 8M: read result.dynamic_keys directly.
                            **(
                                {"dynamic_keys": [redact_record(key) for key in keys]}
                                if (keys := getattr(result, "dynamic_keys", None))
                                else {}
                            ),
                        }
                        for result in results
                    ],
                }
            )

    anonymous_fields: tuple[tuple[str, str], ...] = (
        ("header", "Authorization"),
        ("header", "Cookie"),
    )
