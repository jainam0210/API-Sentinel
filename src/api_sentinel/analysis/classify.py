"""Deterministic classification of check and transport observations."""

from collections.abc import Iterable
from dataclasses import dataclass

from api_sentinel.contracts.results import CaseRecord, Category, Classification


@dataclass(frozen=True)
class Finding:
    category: Category
    classification: Classification
    explanation: str


CONFIRMED: Classification = "confirmed_contract_violation"
POTENTIAL: Classification = "potential_implementation_defect"

RULES = {
    "not_a_server_error": Finding(
        "unexpected_server_error", POTENTIAL, "The server returned a 5xx response."
    ),
    "status_code_conformance": Finding(
        "undocumented_status", CONFIRMED, "The response status is absent from the specification."
    ),
    "content_type_conformance": Finding(
        "undocumented_content_type", CONFIRMED, "The response media type is undocumented."
    ),
    "response_schema_conformance": Finding(
        "response_schema_violation",
        CONFIRMED,
        "The response violates the documented schema. The implementation or the spec may be wrong.",
    ),
    "response_headers_conformance": Finding(
        "response_schema_violation",
        CONFIRMED,
        "The response headers violate the documented schema. The implementation or the spec may be wrong.",
    ),
    "negative_data_rejection": Finding(
        "invalid_input_accepted",
        CONFIRMED,
        "The API accepted input that violates the request schema.",
    ),
    "positive_data_acceptance": Finding(
        "valid_input_rejected",
        POTENTIAL,
        "The API rejected input that satisfies the request schema.",
    ),
    "ignored_auth": Finding(
        "auth_enforcement",
        CONFIRMED,
        "The operation did not enforce its documented authentication.",
    ),
    "stateful_inconsistency": Finding(
        "stateful_inconsistency",
        POTENTIAL,
        "The observed sequence violated its expected state transition.",
    ),
    "performance_regression": Finding(
        "performance_regression",
        POTENTIAL,
        "The observed latency exceeded the configured threshold.",
    ),
    "spec_error": Finding(
        "spec_error", "spec_ambiguity", "The specification could not guide this check."
    ),
}
TRANSPORT: dict[str, Category] = {
    "timeout": "timeout",
    "connection_error": "connection_error",
    "dns_error": "connection_error",
    "tls_error": "connection_error",
    "environment_error": "environment_error",
}


def temporary_response(case: CaseRecord) -> bool:
    response = case.response
    return (
        response is not None
        and response.status in {429, 503}
        and any(
            key.casefold() == "retry-after" and value.strip()
            for key, value in response.headers.items()
        )
    )


def unverifiable(case: CaseRecord, check_name: str, flags: Iterable[str]) -> str | None:
    """The unsupported construct that this check depends on, if there is one.

    An operation can use a construct that has nothing to do with the check that failed.
    """
    response = case.response
    media = {k.casefold(): v for k, v in case.request.headers.items()}.get("content-type", "")
    for flag in flags:
        if check_name == "response_schema_conformance":
            if flag == "XML" and response and "xml" in (response.content_type or "").lower():
                return flag
        elif check_name in ("positive_data_acceptance", "negative_data_rejection") and (
            flag.startswith("format: ") or (flag == "XML" and "xml" in str(media).lower())
        ):
            return flag
    return None


def classify(
    case: CaseRecord,
    check_name: str,
    *,
    documented_statuses: tuple[str, ...] = (),
    unsupported: Iterable[str] = (),
    request_valid: bool | None = None,
) -> Finding | None:
    if check_name == "negative_data_rejection" and (
        case.kind == "positive"
        or request_valid is True
        or (request_valid is None and case.kind != "negative")
    ):
        return None
    response = case.response
    if response is None:
        return Finding(
            TRANSPORT.get(check_name, "environment_error"),
            "environment",
            "The request ended without a response.",
        )
    status = response.status
    status_class = str(status // 100)
    documented = {value.lower() for value in documented_statuses}
    if temporary_response(case):
        return Finding(
            "environment_error",
            "environment",
            "The server returned a temporary Retry-After response.",
        )
    if check_name == "not_a_server_error":
        if status_class != "5":
            return None
        if request_valid is None and case.kind in {"positive", "performance", "negative"}:
            request_valid = case.kind != "negative"
        if request_valid is True:
            evidence = "valid input"
        else:
            evidence = "invalid input" if request_valid is False else "input of unverified validity"
        return Finding(
            "unexpected_server_error",
            POTENTIAL,
            f"The server returned a 5xx response to {evidence}.",
        )
    if construct := unverifiable(case, check_name, unsupported):
        return Finding(
            "spec_error",
            "unsupported_validation",
            f"The check could not be trusted because of an unsupported construct ({construct}).",
        )
    if check_name == "status_code_conformance" and not (
        "default" in documented or any(value.startswith(status_class) for value in documented)
    ):
        return Finding(
            "undocumented_status",
            "spec_ambiguity",
            "The specification documents no responses in this status class.",
        )
    if check_name == "negative_data_rejection" and status_class != "2":
        return None
    return RULES.get(
        check_name,
        Finding("invariant_violation", POTENTIAL, "The response violated a configured invariant."),
    )
