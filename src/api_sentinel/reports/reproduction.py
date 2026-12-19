"""Render redacted, portable regression cases."""

import json
import re
import shlex
from typing import Any
from urllib.parse import quote, unquote, urlencode

from pydantic import BaseModel, Field

from api_sentinel.contracts.config import AuthConfig
from api_sentinel.contracts.results import CaseRecord, Data, Failure
from api_sentinel.security.redact import MASK, clean_text, credential_scope, redact, sensitive
from api_sentinel.store.capture import safe_case
from api_sentinel.store.spec_data import spec_data


class ReplayCase(BaseModel):
    case: CaseRecord
    failure: Failure
    base_url: str
    authorization_scheme: str | None = None
    original_size: dict[str, int]
    minimized_size: dict[str, int] | None = None
    expectation: Data = Field(default_factory=dict)
    specification: Data | None = None


def body_metrics(value: Any) -> dict[str, int]:
    def visit(item: Any) -> tuple[int, int]:
        if isinstance(item, dict):
            children = [visit(child) for child in item.values()]
            return 1 + sum(n for n, _ in children), sum(map(len, item)) + sum(
                n for _, n in children
            )
        if isinstance(item, list):
            children = [visit(child) for child in item]
            return 1 + sum(n for n, _ in children), sum(n for _, n in children)
        return 1, len(item) if isinstance(item, str) else 0

    nodes, string_length = visit(value)
    return {
        "json_bytes": len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()),
        "node_count": nodes,
        "string_length_sum": string_length,
    }


def build(
    failure: Failure,
    original: CaseRecord,
    minimized: CaseRecord | None,
    base_url: str,
    auth: AuthConfig,
    expectation: Data | None = None,
) -> ReplayCase:
    with credential_scope(headers=auth.credential_names()):
        safe_original = safe_case(original)
        safe_minimized = safe_case(minimized) if minimized else None
        case = safe_minimized or safe_original
        headers = dict(case.request.headers)
        query = dict(case.request.query)
        cookies = dict(case.request.cookies)
        if (
            failure.check_name != "ignored_auth"
            and auth.kind in {"bearer", "basic", "oauth2_cc"}
            and not any(key.casefold() == "authorization" for key in headers)
        ):
            headers["Authorization"] = MASK
        if failure.check_name != "ignored_auth" and auth.kind == "headers":
            for name in auth.credential_names():
                if not any(key.casefold() == name.casefold() for key in headers):
                    headers[name] = MASK
        if failure.check_name != "ignored_auth" and auth.kind == "api_key" and auth.name:
            if auth.location == "header":
                headers[auth.name] = MASK
            elif auth.location == "cookie":
                cookies[auth.name] = MASK
            else:
                query[auth.name] = MASK
        request = case.request.model_copy(
            update={"headers": headers, "query": query, "cookies": cookies}
        )
        return ReplayCase(
            case=case.model_copy(update={"request": request}),
            failure=Failure.model_validate(redact(failure.model_dump(mode="json"))),
            base_url=clean_text(base_url),
            authorization_scheme="Basic" if auth.kind == "basic" else "Bearer",
            original_size=body_metrics(safe_original.request.body),
            minimized_size=body_metrics(safe_minimized.request.body) if safe_minimized else None,
            expectation=spec_data(expectation or {}),
        )


_PARAMETER = re.compile(r"\{([^{}]+)\}")
_HTTP_TOKEN = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")


def request_path(case: CaseRecord) -> str:
    request = case.request
    path = request.path_template
    if (
        not path.startswith("/")
        or path.startswith("//")
        or any(c in path for c in ("?", "#", "\\", "\r", "\n"))
    ):
        raise ValueError("Case has an invalid request path")

    def replace(match: re.Match[str]) -> str:
        value = request.path.get(match[1])
        if value is None or value == MASK or sensitive(match[1]):
            raise ValueError("Case requires a path parameter")
        return quote(str(value), safe="")

    path = _PARAMETER.sub(replace, path)
    if any(part in {".", ".."} for part in unquote(path).split("/")) or "{" in path or "}" in path:
        raise ValueError("Case has an invalid request path")
    return quote(path, safe="/%:@!$&'()*+,;=-._~")


def key_value_pairs(data: dict[str, Any]) -> list[tuple[str, str]]:
    pairs = []
    for key, value in data.items():
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str):
                encoded = item
            else:
                encoded = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
            pairs.append((key, encoded))
    return pairs


def payload(item: ReplayCase) -> dict[str, Any]:
    request = item.case.request
    if request.body_truncated:
        raise ValueError("The captured request body was truncated")
    if not _HTTP_TOKEN.fullmatch(request.method):
        raise ValueError("Case has an invalid method")
    headers = {
        key: value
        for key, value in request.headers.items()
        if key.lower()
        not in {
            "host",
            "content-length",
            "transfer-encoding",
            "connection",
            "proxy-authorization",
        }
    }
    if request.content_type and not any(key.casefold() == "content-type" for key in headers):
        headers["Content-Type"] = request.content_type
    if any(
        not _HTTP_TOKEN.fullmatch(key) or "\r" in value or "\n" in value
        for key, value in headers.items()
    ):
        raise ValueError("Case has an invalid request header")
    body = request.body
    if body is not None and not isinstance(body, str):
        body = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    return {
        "method": request.method,
        "base_url": item.base_url,
        "path": request_path(item.case),
        "headers": headers,
        "authorization_scheme": item.authorization_scheme,
        "body": body,
        "query": key_value_pairs(request.query),
        "cookies": key_value_pairs(request.cookies),
        "check": item.failure.check_name,
        "expectation": item.expectation,
        "id": item.failure.id,
    }


def credential_variable(name: str) -> str:
    if name.casefold() == "authorization":
        return "API_SENTINEL_TOKEN"
    return "API_SENTINEL_" + re.sub(r"[^A-Z0-9]", "_", name.upper())


def curl(item: ReplayCase) -> str:
    request = payload(item)
    parts = ["curl", "--disable", "--globoff", "--request", shlex.quote(request["method"])]
    for name, value in request["headers"].items():
        argument = shlex.quote(f"{name}: {value}")
        if value == MASK:
            scheme = (
                (request["authorization_scheme"] or "Bearer") + " "
                if name.casefold() == "authorization"
                else ""
            )
            variable = credential_variable(name)
            argument = f'{shlex.quote(f"{name}: {scheme}")}"${{{variable}:?Set {variable}}}"'
        parts.extend(("--header", argument))
    for name, value in request["cookies"]:
        argument = shlex.quote(f"{name}={value}")
        if value == MASK:
            variable = credential_variable(name)
            argument = f'{shlex.quote(f"{name}=")}"${{{variable}:?Set {variable}}}"'
        parts.extend(("--cookie", argument))
    for name, value in request["query"]:
        if value == MASK:
            variable = credential_variable(name)
            parts.extend(
                ("--url-query", f'{shlex.quote(f"{name}=")}"${{{variable}:?Set {variable}}}"')
            )
        else:
            parts.extend(("--url-query", shlex.quote("+" + urlencode([(name, value)]))))
    if request["body"] is not None:
        if "\x00" in request["body"]:
            raise ValueError("The request body contains a NUL character")
        parts.extend(("--data-raw", shlex.quote(request["body"])))
    parts.extend(("--url", shlex.quote(request["base_url"].rstrip("/") + request["path"])))
    return " ".join(parts) + "\n"
