from typing import Any

import schemathesis as st
from schemathesis.core.transport import Response

from api_sentinel.contracts.config import Checks
from api_sentinel.contracts.results import CheckResult

from .invariants import evaluate

BUILTINS = {name: getattr(st.checks, name) for name in Checks().enabled if name != "ignored_auth"}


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
            (name == "positive_data_acceptance" and (negative or anonymous))
            or (name == "negative_data_rejection" and not negative)
            or (name == "not_a_server_error" and negative)
            or (name == "response_schema_conformance" and response.stream_cut_short)
        ):
            result.result = "skip"
            continue
        try:
            case.validate_response(response, checks=[BUILTINS[name]])
        except AssertionError as error:
            result.result = "fail"
            # Never persist the library reproduction command or raw exception.
            result.message = name
            for failure in getattr(error, "exceptions", ()):
                path = getattr(failure, "instance_path", None)
                if path:
                    result.message += " /" + "/".join(map(str, path))
        if name == "negative_data_rejection":
            if 400 <= status < 500:
                result.result = "pass"
            elif 200 <= status < 300:
                result.result = "fail"
        if name == "positive_data_acceptance" and 400 <= status < 500:
            result.result = "fail"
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
