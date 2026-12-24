from datetime import UTC, datetime

import pytest

from api_sentinel.analysis.classify import classify
from api_sentinel.analysis.fingerprint import fingerprint
from api_sentinel.analysis.grouping import failure_record
from api_sentinel.contracts.results import CaseRecord, ResponseRecord
from tests.fixtures.mock_data import case as fixture_case


def observation(
    status=200, *, case_id="c", kind="positive", headers=None, checks=None, body=None, elapsed=10
):
    response = (
        ResponseRecord(
            status=status,
            headers=headers or {},
            body=body,
            content_type="application/json",
            size=10,
        )
        if status is not None
        else None
    )
    record = fixture_case.model_dump()
    record.update(
        id=case_id,
        kind=kind,
        response=response,
        elapsed_ms=elapsed,
        checks=checks or [],
        sequence_id=None,
        step_index=None,
    )
    return CaseRecord.model_validate(record)


@pytest.mark.parametrize(
    "status,kind,check,documented,headers,unsupported,valid,category,classification",
    [
        (
            500,
            "positive",
            "not_a_server_error",
            (),
            {},
            (),
            None,
            "unexpected_server_error",
            "potential_implementation_defect",
        ),
        (
            500,
            "boundary",
            "not_a_server_error",
            (),
            {},
            (),
            True,
            "unexpected_server_error",
            "potential_implementation_defect",
        ),
        (
            200,
            "positive",
            "response_schema_conformance",
            (),
            {},
            (),
            None,
            "response_schema_violation",
            "confirmed_contract_violation",
        ),
        (
            200,
            "positive",
            "response_headers_conformance",
            (),
            {},
            (),
            None,
            "response_schema_violation",
            "confirmed_contract_violation",
        ),
        (
            409,
            "positive",
            "status_code_conformance",
            ("200",),
            {},
            (),
            None,
            "undocumented_status",
            "spec_ambiguity",
        ),
        (
            409,
            "positive",
            "status_code_conformance",
            ("400",),
            {},
            (),
            None,
            "undocumented_status",
            "confirmed_contract_violation",
        ),
        (
            202,
            "negative",
            "negative_data_rejection",
            (),
            {},
            (),
            None,
            "invalid_input_accepted",
            "confirmed_contract_violation",
        ),
        (
            200,
            "positive",
            "response_schema_conformance",
            (),
            {},
            ("XML",),
            None,
            "spec_error",
            "unsupported_validation",
        ),
        (None, "positive", "timeout", (), {}, False, None, "timeout", "environment"),
        (None, "positive", "dns_error", (), {}, False, None, "connection_error", "environment"),
        (None, "positive", "tls_error", (), {}, False, None, "connection_error", "environment"),
        (
            503,
            "positive",
            "not_a_server_error",
            (),
            {"rEtRy-AfTeR": "10"},
            (),
            None,
            "environment_error",
            "environment",
        ),
        (
            429,
            "positive",
            "status_code_conformance",
            (),
            {"Retry-After": "10"},
            (),
            None,
            "environment_error",
            "environment",
        ),
        (
            415,
            "positive",
            "content_type_conformance",
            (),
            {},
            (),
            None,
            "undocumented_content_type",
            "confirmed_contract_violation",
        ),
        (
            422,
            "positive",
            "positive_data_acceptance",
            (),
            {},
            (),
            None,
            "valid_input_rejected",
            "potential_implementation_defect",
        ),
        (
            200,
            "positive",
            "ignored_auth",
            (),
            {},
            (),
            None,
            "auth_enforcement",
            "confirmed_contract_violation",
        ),
        (
            200,
            "stateful",
            "stateful_inconsistency",
            (),
            {},
            (),
            None,
            "stateful_inconsistency",
            "potential_implementation_defect",
        ),
        (
            200,
            "positive",
            "a_custom_invariant",
            (),
            {},
            (),
            None,
            "invariant_violation",
            "potential_implementation_defect",
        ),
        (
            200,
            "performance",
            "performance_regression",
            (),
            {},
            (),
            None,
            "performance_regression",
            "potential_implementation_defect",
        ),
    ],
)
def test_classification_table(
    status, kind, check, documented, headers, unsupported, valid, category, classification
):
    case = observation(status, kind=kind, headers=headers)
    if unsupported:
        case.response.content_type = "application/xml"
    value = classify(
        case, check, documented_statuses=documented, unsupported=unsupported, request_valid=valid
    )
    assert (value.category, value.classification) == (category, classification)
    if category == "response_schema_violation":
        assert "implementation or the spec may be wrong" in value.explanation
    if kind == "boundary":
        assert "valid input" in value.explanation


def test_fingerprint_normalizes_observations_but_preserves_distinct_paths():
    keys = set()
    for i in range(200):
        schema_path = ("items", i, ("name", "price", "count")[i % 3])
        ts = datetime(2026, 1, 1, 1, 2, i % 60, tzinfo=UTC).isoformat()
        message = f'Invalid "{i}" from user{i}@example.test at {ts}, ref 12345678-abcd-1234-abcd-{i:012x} (index {i})'
        keys.add(
            fingerprint(
                "list", "response_schema_violation", "schema", 200 + i % 5, schema_path, message
            )
        )
    assert len(keys) == 3
    assert fingerprint("list", "c", "check", 200, "/data/3/value", "bad 3") == fingerprint(
        "list",
        "c",
        "check",
        204,
        "/data/8/value",
        "bad 8",
    )
    assert fingerprint("list", "c", "check", 200, "/data/3/value", "bad 3") != fingerprint(
        "list",
        "c",
        "check",
        400,
        "/data/8/value",
        "bad 8",
    )


@pytest.mark.parametrize(
    "outcomes,label",
    [
        ([True, True, True], "deterministic"),
        ([True, False, True], "flaky"),
        ([False, False, False], "not_reproduced"),
    ],
)
def test_failure_retains_capture_metadata(outcomes, label):
    case = observation(500)
    minimized = case.model_copy(update={"id": "smaller"})
    failure = failure_record(
        case,
        classify(case, "not_a_server_error"),
        "not_a_server_error",
        42,
        minimized=minimized,
        replay_outcomes=outcomes,
    )
    assert failure.original_case_id == case.id
    assert failure.minimized_case_id == "smaller"
    assert failure.minimization == "succeeded"
    assert failure.reproducibility == label
    assert failure.seed == 42


def test_explicitly_invalid_input_with_5xx_is_labelled_and_never_counted_as_accepted():
    case = observation(500, kind="positive")
    finding = classify(case, "not_a_server_error", request_valid=False)
    assert (finding.category, finding.classification) == (
        "unexpected_server_error",
        "potential_implementation_defect",
    )
    assert finding.explanation == "The server returned a 5xx response to invalid input."
    assert classify(observation(500, kind="negative"), "negative_data_rejection") is None


@pytest.mark.parametrize("request_valid", [None, True, False])
def test_positive_case_never_produces_a_negative_rejection_finding(request_valid):
    assert (
        classify(
            observation(200, kind="positive"),
            "negative_data_rejection",
            request_valid=request_valid,
        )
        is None
    )
    assert (
        classify(
            observation(200, kind="negative"),
            "negative_data_rejection",
            request_valid=True,
        )
        is None
    )


XML_SCHEMA = "response_schema_conformance"


@pytest.mark.parametrize(
    "status,check,flags,media,expected",
    [
        (200, XML_SCHEMA, ["XML"], "application/xml", "unsupported_validation"),
        (200, XML_SCHEMA, ["XML"], "application/json", "confirmed_contract_violation"),
        (200, XML_SCHEMA, ["callbacks", "webhooks"], "application/xml",
         "confirmed_contract_violation"),
        (200, "negative_data_rejection", ["format: iban"], "application/json",
         "unsupported_validation"),
        (400, "positive_data_acceptance", ["format: iban"], "application/json",
         "unsupported_validation"),
        (200, "status_code_conformance", ["XML", "format: iban"], "application/xml",
         "confirmed_contract_violation"),
        # A crash is a crash, whatever the specification uses.
        (500, "not_a_server_error", ["XML", "format: iban"], "application/xml",
         "potential_implementation_defect"),
    ],
)  # fmt: skip
def test_an_unsupported_construct_only_excuses_the_checks_it_affects(
    status, check, flags, media, expected
):
    kind = "negative" if check == "negative_data_rejection" else "positive"
    case = observation(status, kind=kind)
    case.response.content_type = media
    result = classify(case, check, documented_statuses=("200",), unsupported=flags)
    assert result.classification == expected
    if expected == "unsupported_validation":
        assert result.category == "spec_error" and flags[0] in result.explanation
