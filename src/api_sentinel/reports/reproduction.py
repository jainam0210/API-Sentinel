"""Render redacted, portable regression cases."""

import json
import re
import shlex
from base64 import b64decode, b64encode
from typing import Any, Literal
from urllib.parse import quote, unquote, urlencode

from pydantic import BaseModel, Field

from api_sentinel.contracts.config import SAFE, AuthConfig
from api_sentinel.contracts.results import CaseRecord, Data, Failure, RequestSize
from api_sentinel.engine.capture import is_json, request_size, sent_body, sent_bytes
from api_sentinel.security.redact import MASK, clean_text, redact_record, sensitive
from api_sentinel.store.capture import env_credentials, run_scope, safe_case
from api_sentinel.store.spec_data import spec_data


class ReplayCase(BaseModel):
    case: CaseRecord
    failure: Failure
    base_url: str
    authorization_scheme: str | None = None
    # The plain dictionary and "unavailable" forms load exports written before contracts 5.0.0.
    original_size: RequestSize | dict[str, int] | Literal["unavailable"]
    minimized_size: RequestSize | dict[str, int] | Literal["unavailable"] | None = None
    expectation: Data = Field(default_factory=dict)
    specification: Data | None = None
    engine_versions: dict[str, str] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)


def build(
    failure: Failure,
    original: CaseRecord,
    minimized: CaseRecord | None,
    base_url: str,
    auth: AuthConfig,
    expectation: Data | None = None,
) -> ReplayCase:
    with run_scope(auth):
        safe_original = safe_case(original)
        safe_minimized = safe_case(minimized) if minimized else None
        case = safe_minimized or safe_original
        headers = dict(case.request.headers)
        query = dict(case.request.query)
        cookies = dict(case.request.cookies)
        if (
            failure.check_name not in {"ignored_auth", "auth_enforcement"}
            and auth.kind in {"bearer", "basic", "oauth2_cc"}
            and not any(key.casefold() == "authorization" for key in headers)
        ):
            headers["Authorization"] = MASK
        if (
            failure.check_name not in {"ignored_auth", "auth_enforcement"}
            and auth.kind == "headers"
        ):
            for name in auth.credential_names():
                if not any(key.casefold() == name.casefold() for key in headers):
                    headers[name] = MASK
        if (
            failure.check_name not in {"ignored_auth", "auth_enforcement"}
            and auth.kind == "api_key"
            and auth.name
        ):
            if auth.location == "header":
                if not any(key.casefold() == auth.name.casefold() for key in headers):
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
            failure=Failure.model_validate(redact_record(failure)),
            base_url=clean_text(base_url),
            # Custom headers and API keys hold the whole value, so nothing is put before it.
            authorization_scheme={"basic": "Basic", "headers": "", "api_key": ""}.get(
                auth.kind, "Bearer"
            ),
            original_size=request_size(safe_original.request),
            minimized_size=request_size(safe_minimized.request) if safe_minimized else None,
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


def sequence_step(case: CaseRecord) -> str | None:
    """Why a case cannot run on its own, or None. Its identifiers belonged to its sequence."""
    if case.step_index is None and (case.kind != "stateful" or case.request.method in SAFE):
        return None
    reason = "One step of a stateful sequence cannot run alone: it needs the rows that run created."
    if case.sequence_id is None:
        return reason
    run, sequence = [re.sub(r"[^\w-]", "", item) for item in (case.run_id, case.sequence_id)]
    return f"{reason} For a saved run use: api-sentinel replay-sequence {run} {sequence}"


def payload(item: ReplayCase) -> dict[str, Any]:
    case = safe_case(item.case)
    if reason := sequence_step(case):
        raise ValueError(reason)
    request = case.request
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
    # Bytes that are not text travel as base64. Any other body is text.
    raw = sent_bytes(request) if request.body_encoding == "base64" else None
    if raw is not None:
        body = None
    elif (
        request.body_encoding is None
        and sent_body(request)
        and (is_json(request.content_type) or not isinstance(body, str))
    ):
        body = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
    return {
        "method": request.method,
        "base_url": clean_text(item.base_url),
        "path": request_path(case),
        "headers": headers,
        "authorization_scheme": item.authorization_scheme,
        "body": body,
        "body_base64": request.body if raw is not None else None,
        "query": key_value_pairs(request.query),
        "cookies": key_value_pairs(request.cookies),
        "check": item.failure.check_name,
        "expectation": spec_data(item.expectation),
        "id": item.failure.id,
    }


# Every variable the tool itself reads, the exported pytest file included. A test
# collects the reads from the code and fails when one is missing here.
RESERVED_VARIABLES = frozenset(
    {
        "API_SENTINEL_AUTH",
        "API_SENTINEL_AUTHORIZED",
        "API_SENTINEL_BASE_URL",
        "API_SENTINEL_BASELINE",
        "API_SENTINEL_CONCURRENCY",
        "API_SENTINEL_CONFIG",
        "API_SENTINEL_CORPUS_PER_OP",
        "API_SENTINEL_DB",
        "API_SENTINEL_FAIL_ON",
        "API_SENTINEL_FORMAT",
        "API_SENTINEL_LABEL",
        "API_SENTINEL_LOCAL_SPEC_ORIGIN",
        "API_SENTINEL_MAX_EXAMPLES",
        "API_SENTINEL_MAX_REQUEST_BYTES",
        "API_SENTINEL_MAX_REQUESTS_TOTAL",
        "API_SENTINEL_MAX_RESPONSE_BYTES",
        "API_SENTINEL_MAX_RUN_SECONDS",
        "API_SENTINEL_MAX_STATEFUL_STEPS",
        "API_SENTINEL_OASDIFF",
        "API_SENTINEL_RATE_LIMIT_RPS",
        "API_SENTINEL_RELATIVE_LATENCY_THRESHOLD",
        "API_SENTINEL_REPORT_DIR",
        "API_SENTINEL_REQUEST_TIMEOUT_S",
        "API_SENTINEL_SAVE",
        "API_SENTINEL_SEED",
        "API_SENTINEL_STRATEGIES",
        "API_SENTINEL_TOKEN",
        "API_SENTINEL_WEB_DIR",
    }
)


def credential_variable(name: str) -> str:
    """The variable an export reads a masked value from. Setting it never configures the tool."""
    variable = "API_SENTINEL_" + re.sub(r"[^A-Z0-9]", "_", name.upper())
    while variable in RESERVED_VARIABLES:
        variable += "_CREDENTIAL"
    return variable


def reference_for(auth: AuthConfig, location: str, name: str) -> str | None:
    """The configured reference whose value belongs in a masked request field."""
    references = auth.references()
    wanted = name.casefold()
    if auth.kind == "headers" and location == "header":
        return next((ref for key, ref in references.items() if key.casefold() == wanted), None)
    if auth.kind == "api_key" and location == auth.location:
        return (
            next(iter(references.values()), None) if wanted == str(auth.name).casefold() else None
        )
    if location == "header" and wanted == "authorization" and references:
        if auth.kind == "bearer":
            return next(iter(references.values()))
        if auth.kind in ("basic", "oauth2_cc"):
            return ", ".join(references.values())
    return None


def placeholders(items: list[ReplayCase], auth: AuthConfig) -> dict[str, str]:
    """Which credential reference each variable in a cURL export stands for."""
    found = {}
    for item in items:
        try:
            request = payload(item)
        except ValueError:
            continue  # An unavailable capture has no command, so no placeholder.
        fields = [
            *(("header", name, value) for name, value in request["headers"].items()),
            *(("cookie", name, value) for name, value in request["cookies"]),
            *(("query", name, value) for name, value in request["query"]),
        ]
        for location, name, value in fields:
            if value == MASK and (reference := reference_for(auth, location, name)):
                found[credential_variable(name)] = clean_text(reference)
    return dict(sorted(found.items()))


def placeholder_notes(found: dict[str, str], auth: AuthConfig) -> str:
    """One comment per variable saying what to put in it."""
    lines = []
    for variable, reference in found.items():
        if auth.kind == "basic":
            what = f"the base64 of user:password from {reference}"
        elif auth.kind == "oauth2_cc":
            what = f"an access token issued for {reference}"
        else:
            what = f"the value of {reference}"
        lines.append(f"# Set {variable} to {what} before running\n")
    return "".join(lines)


def curl(item: ReplayCase) -> str:
    return _curl(item, {})


def confirmed_curl(items: list[ReplayCase], auth: AuthConfig) -> str:
    """Resolve only configured HTTP credentials for the CLI stdout path."""
    resolved = env_credentials(auth)
    if len(resolved) != len(auth.values) or not resolved or auth.kind == "oauth2_cc":
        raise ValueError("This export requires configured environment-backed HTTP credentials")
    credentials = {}
    if auth.kind == "headers":
        credentials = {("header", name.casefold()): value for name, value in resolved.items()}
    elif auth.kind == "api_key" and auth.location and auth.name and len(resolved) == 1:
        name = auth.name.casefold() if auth.location == "header" else auth.name
        credentials[auth.location, name] = next(iter(resolved.values()))
    elif auth.kind == "bearer" and "token" in resolved:
        credentials["header", "authorization"] = "Bearer " + resolved["token"]
    elif auth.kind == "basic" and {"username", "password"} <= resolved.keys():
        pair = f"{resolved['username']}:{resolved['password']}"
        credentials["header", "authorization"] = "Basic " + b64encode(pair.encode()).decode()
    else:
        raise ValueError("Missing credential for the configured HTTP authentication scheme")
    if any(any(char in value for char in "\r\n\0") for value in credentials.values()):
        raise ValueError("Credential contains unsupported control characters")
    with run_scope(auth):
        return "".join(_curl(item, credentials) for item in items)


def _curl(item: ReplayCase, credentials: dict[tuple[str, str], str]) -> str:
    if reason := sequence_step(item.case):
        return f"# {reason}\n"
    request = payload(item)
    pipe = ""
    parts = ["curl", "--disable", "--globoff", "--request", shlex.quote(request["method"])]
    for name, value in request["headers"].items():
        argument = shlex.quote(f"{name}: {value}")
        resolved = credentials.get(("header", name.casefold()))
        if (
            value == MASK
            and resolved is not None
            and item.failure.check_name not in {"ignored_auth", "auth_enforcement"}
        ):
            argument = shlex.quote(f"{name}: {resolved}")
        elif value == MASK:
            kind = request["authorization_scheme"]
            kind = "Bearer" if kind is None else kind  # Exports before this field was optional.
            scheme = f"{kind} " if kind and name.casefold() == "authorization" else ""
            variable = credential_variable(name)
            argument = f'{shlex.quote(f"{name}: {scheme}")}"${{{variable}:?Set {variable}}}"'
        parts.extend(("--header", argument))
    for name, value in request["cookies"]:
        argument = shlex.quote(f"{name}={value}")
        resolved = credentials.get(("cookie", name))
        if (
            value == MASK
            and resolved is not None
            and item.failure.check_name not in {"ignored_auth", "auth_enforcement"}
        ):
            argument = shlex.quote(f"{name}={resolved}")
        elif value == MASK:
            variable = credential_variable(name)
            argument = f'{shlex.quote(f"{name}=")}"${{{variable}:?Set {variable}}}"'
        parts.extend(("--cookie", argument))
    for name, value in request["query"]:
        resolved = credentials.get(("query", name))
        if (
            value == MASK
            and resolved is not None
            and item.failure.check_name not in {"ignored_auth", "auth_enforcement"}
        ):
            parts.extend(("--url-query", shlex.quote("+" + urlencode([(name, resolved)]))))
        elif value == MASK:
            variable = credential_variable(name)
            parts.extend(
                ("--url-query", f'{shlex.quote(f"{name}=")}"${{{variable}:?Set {variable}}}"')
            )
        else:
            parts.extend(("--url-query", shlex.quote("+" + urlencode([(name, value)]))))
    if request["body_base64"] is not None:
        # printf is the portable way to write any byte. Its escapes are octal.
        octal = "".join(f"\\{byte:03o}" for byte in b64decode(request["body_base64"]))
        pipe = f"printf '{octal}' | "
        parts.extend(("--data-binary", "@-"))
    elif request["body"] is not None:
        if "\x00" in request["body"]:
            raise ValueError("The request body contains a NUL character")
        parts.extend(("--data-raw", shlex.quote(request["body"])))
    parts.extend(("--url", shlex.quote(request["base_url"].rstrip("/") + request["path"])))
    return pipe + " ".join(parts) + "\n"
