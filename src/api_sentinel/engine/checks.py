import json
from itertools import islice
from typing import Any

import schemathesis as st
from schemathesis.core.transport import Response

from api_sentinel.analysis.fingerprint import normalize_path
from api_sentinel.analysis.response_keys import child, dynamic_keys, locate
from api_sentinel.contracts.config import Checks
from api_sentinel.contracts.results import CheckResult, DynamicKeys

from .invariants import evaluate

BUILTINS = {name: getattr(st.checks, name) for name in Checks().enabled if name != "ignored_auth"}
ACCEPTANCE = ("positive_data_acceptance", "negative_data_rejection")
# Schemathesis accepts these refusals of valid input, such as an identifier that is gone.
REFUSALS = (401, 403, 404, 409, 429)
# One broken response can violate a schema everywhere. This many violations are kept.
MAX_VIOLATIONS = 20
# The validator is stopped here, so a huge invalid list cannot stall a run.
MAX_ERRORS = 5000


def described_keys(case: st.Case[Any], response: Response) -> list[DynamicKeys]:
    """Read which object keys in the reply are data from the documented response schema."""
    definition = case.operation.responses.find_by_status_code(response.status_code)
    if definition is None:
        return []
    documented = definition.definition
    content = documented.get("content")
    if isinstance(content, dict):
        sent = response.headers.get("content-type", [""])[0].partition(";")[0].strip().lower()
        media = next((v for k, v in content.items() if k.lower() == sent), None)
        documented = media or next(iter(content.values()), None) or {}
    schema = documented.get("schema")
    if schema is None:
        return []
    try:
        body = json.loads(response.content)
        return dynamic_keys(case.operation.schema.raw_schema, schema, body)
    except (ValueError, RecursionError):
        return []


def body_errors(case: st.Case[Any], response: Response) -> list[tuple[Any, str, str | None]]:
    """Every schema violation in the body as its place, its keyword and any missing property.

    The library reports one failure for each schema path. Two missing properties, or one
    component broken in two places, would look like a single violation.
    """
    definition = case.operation.responses.find_by_status_code(response.status_code)
    if definition is None:
        return []
    try:
        resolved = definition.get_schema(response.headers.get("content-type", [None])[0])
        validator = definition.get_validator(resolved.media_type)
        body = json.loads(response.content)
        errors = islice(validator.iter_errors(body), MAX_ERRORS) if validator else ()
        return [
            (error.instance_path, str(error.schema_path[-1]), getattr(error.kind, "property", None))
            for error in errors
            if error.schema_path
        ]
    except (ValueError, LookupError, st.errors.InvalidSchema):
        return []


def violations(
    error: AssertionError, keys: list[DynamicKeys], case: st.Case[Any], response: Response
) -> list[str]:
    """Where each schema failure is and the keyword that failed, without captured values."""
    found: dict[str, str] = {}

    def add(path: str, keyword: str, missing: str | None = None) -> None:
        if keyword == "required" and missing is not None:
            path = child(path, missing)
        text = f"{path or '/'} ({keyword})"
        # A list of a thousand broken items is one violation, shown at the first of them.
        found.setdefault(str(normalize_path(text)), text)

    in_body = False
    failures: tuple[Any, ...] = getattr(error, "exceptions", (error,))
    for failure in failures:
        for header in getattr(failure, "missing_headers", ()):
            add(child("/headers", header), "required")
        schema_path = getattr(failure, "schema_path", None)
        if not schema_path:
            continue
        # A header failure names the header. Its instance path starts at the header value.
        location = tuple(getattr(failure, "location", ()))
        if location[:1] == ("headers",):
            add(
                child("/headers", str(location[1])) + locate(failure.instance_path, []),
                str(schema_path[-1]),
            )
        elif not in_body:
            in_body = True
            errors = body_errors(case, response)
            for path, keyword, missing in errors or [
                (failure.instance_path, str(schema_path[-1]), None)
            ]:
                add(locate(path, keys), keyword, missing)
    return list(found.values())[:MAX_VIOLATIONS]


def check(
    case: st.Case[Any],
    response: Response,
    checks: Checks,
    request: dict[str, Any],
    reply: dict[str, Any],
    *,
    negative: bool,
    anonymous: bool,
    operation_id: str,
    probe: bool = False,
    judged: bool = True,
    authenticated: bool = False,
) -> list[CheckResult]:
    status = response.status_code
    if status in (429, 503) and "retry-after" in response.headers:
        return [CheckResult(name="environment", result="fail", message="Retry-After")]
    if probe:
        return [
            CheckResult(name="auth_enforcement", result="pass" if status in (401, 403) else "fail")
        ]
    results = []
    for name in checks.enabled:
        result = CheckResult(name=name, result="pass")
        results.append(result)
        if name in ("ignored_auth", "auth_enforcement"):
            # The library check may send extra requests outside the rate and origin policy.
            if not anonymous:
                result.result = "skip"
            elif status not in (401, 403):
                result.result = "fail"
            continue
        if (
            (name in ACCEPTANCE and not judged)
            or (name == "positive_data_acceptance" and (negative or anonymous))
            or (name == "negative_data_rejection" and not negative)
            or (name == "not_a_server_error" and negative)
            or (name == "response_schema_conformance" and response.stream_cut_short)
        ):
            result.result = "skip"
            continue
        if name == "response_schema_conformance":
            result.dynamic_keys = described_keys(case, response)
        try:
            case.validate_response(response, checks=[BUILTINS[name]])
        except AssertionError as error:
            result.result = "fail"
            # Never persist the library reproduction command or raw exception.
            result.message = name
            if located := violations(error, result.dynamic_keys, case, response):
                result.message = f"{name} {located[0]}"
                results.extend(
                    CheckResult(name=name, result="fail", message=f"{name} {item}")
                    for item in located[1:]
                )
        if name == "negative_data_rejection" and 400 <= status < 500:
            result.result = "pass"
        elif (name == "negative_data_rejection" and 200 <= status < 400) or (
            name == "positive_data_acceptance" and 400 <= status < 500
        ):
            # A case rebuilt for replay has no generation metadata, so the status decides.
            # For a generated case the library knows which inputs the reply may refuse or accept.
            if case.meta is not None:
                if result.result == "pass":
                    result.result = "skip"
            elif name == "negative_data_rejection" or status not in REFUSALS:
                # The same words as the library's own failure above, so that a replay has the
                # identity of the failure it repeats.
                result.result, result.message = "fail", name
        if name == "positive_data_acceptance" and status == 401 and authenticated:
            # The library allows 401 because generated credentials may not exist. These are
            # the user's own, sent to an operation that requires them.
            result.result, result.message = "fail", name
    for rule in checks.invariants:
        if rule.operation not in (operation_id, f"{case.method.upper()} {case.path}", "*"):
            continue
        try:
            ok = evaluate(rule.assertion, request, reply)
        except (ValueError, KeyError, TypeError, TimeoutError):
            ok = False
        results.append(
            CheckResult(
                name=rule.name,
                result="pass" if ok else "fail",
                message="" if ok else "Invariant failed",
            )
        )
    return results
