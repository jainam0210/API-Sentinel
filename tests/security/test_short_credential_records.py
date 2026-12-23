"""A one-digit credential overlaps identifiers, keys, times and counts.

Only untrusted values are masked, so every record still satisfies its contract.
Configured credentials have at least eight characters (D-log-54). A token that a
target issues during a run can still be shorter.
"""

from datetime import UTC, datetime

import pytest

from api_sentinel.cli.output import read_report
from api_sentinel.contracts import RunConfig
from api_sentinel.contracts import results as r
from api_sentinel.reports.render import report_export
from api_sentinel.security.redact import (
    HIDDEN_URL,
    MASK,
    credential_scope,
    holds_credential,
    redact,
    redact_record,
)
from api_sentinel.store.capture import safe_case
from tests.fixtures import mock_data

PIN = "7"
MOMENT = datetime(2027, 7, 7, 17, 17, 7, 777000, tzinfo=UTC)


def records():
    case = mock_data.case.model_copy(
        update={
            "id": "c7",
            "run_id": "r7",
            "elapsed_ms": 7.5,
            "timestamp": MOMENT,
            "request": r.RequestRecord(
                method="GET",
                path_template="/books/{id}",
                path={"id": 7},
                query={"q": "pin 7", "n": 17},
                headers={"X-Echo": "7"},
            ),
            "response": r.ResponseRecord(status=507, size=77, body={"pin": 7, "text": "a7"}),
        }
    )
    failure = mock_data.failure.model_copy(
        update={"id": "f7", "run_id": "r7", "original_case_id": "c7", "timestamp": MOMENT}
    )
    return case, failure


def test_captured_values_are_masked_and_measured_fields_kept():
    case, failure = records()
    with credential_scope(values=[PIN]):
        safe = safe_case(case)
        stored = r.Failure.model_validate(redact_record(failure))
    assert (safe.id, safe.run_id, safe.timestamp) == ("c7", "r7", MOMENT)
    assert (stored.id, stored.original_case_id, stored.timestamp) == ("f7", "c7", MOMENT)
    assert (safe.elapsed_ms, safe.response.status, safe.response.size) == (7.5, 507, 77)
    assert safe.request.path == {"id": MASK}
    assert safe.request.query == {"q": f"pin {MASK}", "n": MASK}
    assert safe.request.headers == {"X-Echo": MASK}
    assert safe.response.body == {"pin": MASK, "text": f"a{MASK}"}
    assert safe.request.method == "GET" and safe.kind == case.kind
    # Numbers are only masked in captured data.
    assert redact({"count": 7}) == {"count": 7}


def test_exports_of_such_a_run_still_load(tmp_path):
    _, failure = records()
    timing = mock_data.perf.operations[0].model_copy(update={"p95_ms": 7.0, "n": 7})
    report = mock_data.report.model_copy(
        update={
            "failures": [failure],
            "performance": mock_data.perf.model_copy(update={"operations": [timing]}),
        }
    )
    with credential_scope(values=[PIN]):
        (tmp_path / "run.json").write_text(report_export(report, "json").content)
    loaded = read_report(tmp_path / "run.json")
    assert loaded.failures[0].timestamp == MOMENT and loaded.failures[0].id == "f7"
    assert loaded.performance.operations[0].p95_ms == 7.0
    assert loaded.performance.operations[0].n == 7


def test_only_untrusted_configuration_counts_as_holding_the_credential():
    config = mock_data.config.model_dump(mode="json", by_alias=True)
    config["target"]["authorized_at"] = MOMENT.isoformat()
    with credential_scope(values=["2027-07"]):
        assert not holds_credential(RunConfig.model_validate(config))
        config["target"]["name"] = "made 2027-07"
        assert holds_credential(RunConfig.model_validate(config))


@pytest.mark.parametrize("url", ["http://127.0.0.1:7000/", "http://127.0.0.1:8000/"])
def test_a_masked_address_stays_an_address(url):
    data = mock_data.config.model_dump(mode="json", by_alias=True)
    data["target"]["base_url"] = url
    config = RunConfig.model_validate(data)
    with credential_scope(values=["7000"]):
        safe = RunConfig.model_validate(redact_record(config))
    assert str(safe.target.base_url) == (HIDDEN_URL if "7000" in url else url)
