import ast
import json
import re
import runpy
import shlex
import xml.etree.ElementTree as xml
from pathlib import Path
from typing import get_args

import jsonschema
import pytest
from pydantic import BaseModel, ValidationError

from api_sentinel.contracts.config import AuthConfig
from api_sentinel.contracts.results import PhaseSummary, RegressionReport, VolatilePath
from api_sentinel.reports.render import failure_export, report_export
from api_sentinel.reports.reproduction import (
    RESERVED_VARIABLES,
    ReplayCase,
    build,
)
from api_sentinel.security.redact import credential_scope, redact_record
from tests.fixtures.mock_data import case, comparison, diff, failure, report

SECRET = "export-secret-needle-941"
PRIVATE = "password-only-needle-337"
CUSTOM = "custom-only-needle-128"
SCRIPT = "<script>alert('fixture')</script>"


def example():
    original = case.model_copy(deep=True)
    original.request.path_template = "/books/{id}"
    original.request.path = {"id": "item / #"}
    original.request.body = {"password": PRIVATE, "other": SECRET, "list": [1, 2, 3]}
    original.request.headers = {"X-Private-Custom": CUSTOM, "Authorization": "Bearer " + SECRET}
    original.request.query = {"limit": [1, 2]}
    original.response.body = {"message": SCRIPT, "token": PRIVATE}
    miniature = original.model_copy(deep=True)
    miniature.request.body.pop("list")
    auth = AuthConfig(kind="headers", values={"X-Private-Custom": "session:local"})
    return build(
        failure, original, miniature, "http://127.0.0.1:8750", auth, {"responses": {"200": {}}}
    )


@pytest.mark.parametrize("fmt", ["json", "md", "html", "junit", "sarif", "csv", "curl", "pytest"])
def test_every_report_format_redacts_canaries(fmt):
    raw = report.model_copy(deep=True)
    raw.failures[0].explanation = f"{SCRIPT} {SECRET}"
    raw.coverage.operations[0].operation_id = "=untrusted"
    raw.performance.operations[0].operation_id = SECRET
    raw.limitations = [f"Limited to fixtures {SECRET}"]
    raw.run.config = raw.run.config.model_copy(update={"engine_versions": {"hypothesis": "pinned"}})
    with credential_scope(values=[SECRET]):
        exported = report_export(raw, fmt, cases=[example()])
    assert all(value not in exported.content for value in (SECRET, PRIVATE, CUSTOM))
    assert exported.media_type
    assert "pinned" in exported.content and "Limited to fixtures" in exported.content
    if fmt == "json":
        safe = json.loads(exported.content)
        assert safe["run"]["id"] == report.run.id
        assert safe["run"]["config"]["engine_versions"] == {"hypothesis": "pinned"}
    elif fmt == "html":
        assert SCRIPT not in exported.content
        assert "&lt;script&gt;" in exported.content
        assert "Content-Security-Policy" in exported.content
        assert "pinned" in exported.content
    elif fmt == "junit":
        assert xml.fromstring(exported.content).tag == "testsuite"
    elif fmt == "sarif":
        assert json.loads(exported.content)["version"] == "2.1.0"
    elif fmt == "csv":
        assert "'=untrusted" in exported.content
        assert "API specification coverage" in exported.content
    elif fmt == "pytest":
        ast.parse(exported.content)


@pytest.mark.parametrize("fmt", ["json", "curl", "pytest"])
def test_failure_formats_redact_standard_custom_and_configured_secrets(fmt):
    with credential_scope(values=[SECRET]):
        item = example()
        item.engine_versions = {"hypothesis": "pinned"}
        item.limitations = ["Standalone fixture"]
        output = failure_export(item, fmt).content
    assert all(value not in output for value in (SECRET, PRIVATE, CUSTOM))
    assert "pinned" in output and "Standalone fixture" in output
    if fmt == "json":
        payload = ReplayCase.model_validate_json(output)
        before, after = payload.original_size, payload.minimized_size
        assert after.total.json_bytes < before.total.json_bytes
        assert after.body.json_bytes < before.body.json_bytes
        assert payload.case.request.body["password"] == "[REDACTED]"
    elif fmt == "curl":
        assert (
            "${API_SENTINEL_AUTHORIZATION:?" in output
            and "${API_SENTINEL_X_PRIVATE_CUSTOM" in output
        )
        assert "/books/item%20%2F%20%23" in output
        assert "--url-query +limit=1" in output
        assert "--data-raw" in shlex.split(output)
    else:
        ast.parse(output)
        assert "status_code" in output
        assert "follow_redirects=False" in output


@pytest.mark.parametrize("fmt", ["json", "md", "html"])
def test_comparison_and_spec_diff_evidence_is_redacted(fmt):
    regression = comparison.model_copy(deep=True)
    regression.newly_failing[0].fields = {"example": f"{SCRIPT} {SECRET}", "password": PRIVATE}
    spec = diff.model_copy(deep=True)
    spec.changes[0].explanation = f"New schema {SCRIPT} {SECRET}"
    spec.changes[0].old = {"token": CUSTOM}
    with credential_scope(values=[SECRET]):
        content = report_export(report, fmt, comparisons=[regression], spec_diffs=[spec]).content
    assert all(value not in content for value in (SECRET, PRIVATE, CUSTOM))
    if fmt == "json":
        data = json.loads(content)
        assert data["comparisons"][0]["newly_failing"][0]["fields"] == {
            "example": f"{SCRIPT} [REDACTED]",
            "password": "[REDACTED]",
        }
        change = data["spec_diffs"][0]["changes"][0]
        assert change["explanation"].startswith("New schema")
        assert change["old"] == {"token": "[REDACTED]"}
    else:
        assert "Newly failing (1)" in content and "New schema" in content
        assert "<script" not in content
        if fmt == "html":
            assert "<summary>Schema fragments</summary>" in content
            assert "&lt;script&gt;" in content


def test_curl_literal_at_sign_and_shell_metacharacters():
    item = example()
    item.case.request.body = "@untrusted $(ignored)"
    parts = shlex.split(failure_export(item, "curl").content)
    assert parts[parts.index("--data-raw") + 1] == "@untrusted $(ignored)"
    assert "--data-binary" not in parts


def test_truncated_case_is_descriptive_only(tmp_path):
    item = example()
    item.case.request.body_truncated = True
    assert '"body_truncated": true' in failure_export(item, "json").content
    with pytest.raises(ValueError, match="truncated"):
        failure_export(item, "curl")
    assert (
        "# Unavailable request captures: 1" in report_export(report, "curl", cases=[item]).content
    )
    file = tmp_path / "test_repro.py"
    file.write_text(report_export(report, "pytest", cases=[item]).content)
    namespace = runpy.run_path(str(file))
    with pytest.raises(pytest.skip.Exception, match="truncated"):
        namespace["test_api_regression"](namespace["CASES"][0])


def test_generated_pytest_asserts_the_captured_check_on_loopback(tmp_path):
    import http.server
    import os
    from threading import Thread

    from jsonschema.exceptions import ValidationError

    class Fixture(http.server.BaseHTTPRequestHandler):
        status = 500
        count = None

        def do_GET(self):
            self.send_response(self.status)
            if self.count is not None:
                self.send_header("X-Count", self.count)
            self.end_headers()

        def log_message(self, *_):
            pass

    item = example()
    item.case.request.method = "GET"
    item.case.request.headers = {}
    item.case.request.body = None
    item.failure.check_name = "not_a_server_error"
    file = tmp_path / "test_repro.py"
    previous = os.environ.pop("API_SENTINEL_BASE_URL", None)
    try:
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
            item.base_url = f"http://127.0.0.1:{server.server_port}"
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                file.write_text(failure_export(item, "pytest").content)
                generated = runpy.run_path(str(file))
                with pytest.raises(AssertionError, match="500"):
                    generated["test_api_regression"](generated["CASES"][0])
                Fixture.status = 200
                generated["test_api_regression"](generated["CASES"][0])
                schema = {"$ref": "#/components/schemas/Example"}
                document = {
                    "openapi": "3.0.3",
                    "components": {"schemas": {"Example": {"type": "string"}}},
                }
                generated["validate_schema"]("a value", schema, document)
                with pytest.raises(ValidationError):
                    generated["validate_schema"](123, schema, document)

                item.failure.check_name = "response_headers_conformance"
                item.expectation = {
                    "responses": {
                        "200": {
                            "headers": {
                                "X-Count": {"required": True, "schema": {"type": "integer"}},
                            }
                        }
                    }
                }
                file.write_text(failure_export(item, "pytest").content)
                generated = runpy.run_path(str(file))
                with pytest.raises(AssertionError, match="X-Count"):
                    generated["test_api_regression"](generated["CASES"][0])
                Fixture.count = "3"
                with pytest.raises(pytest.skip.Exception, match="X-Count requires non-string"):
                    generated["test_api_regression"](generated["CASES"][0])

                item.failure.check_name = "invariant:fixture"
                file.write_text(failure_export(item, "pytest").content)
                generated = runpy.run_path(str(file))
                with pytest.raises(pytest.skip.Exception, match="invariant:fixture requires"):
                    generated["test_api_regression"](generated["CASES"][0])
            finally:
                server.shutdown()
                thread.join()
    finally:
        if previous is not None:
            os.environ["API_SENTINEL_BASE_URL"] = previous


@pytest.mark.parametrize(
    ("statuses", "hits"),
    [([404, 404], 1), ([404, 405], 2), ([404, 405, 503], 3)],
)
def test_documented_status_hit_counts_in_report_formats(statuses, hits):
    raw = report.model_copy(deep=True)
    (operation,) = raw.coverage.operations
    operation.documented_statuses = ["200", "404", "4XX", "default"]
    operation.observed_statuses = statuses
    coverage = json.loads(report_export(raw, "json").content)["coverage"]
    for item in (coverage, coverage["operations"][0]):
        assert (item["documented_status_hits"], item["documented_status_total"]) == (hits, 4)
    assert f"Documented status hits {hits}/4" in report_export(raw, "md").content
    assert f"<td>{hits}/4 (" in report_export(raw, "html").content
    assert "API specification coverage" in report_export(raw, "json").content


@pytest.mark.parametrize("truncated", [True, False])
def test_incomplete_size(truncated):
    from api_sentinel.contracts.config import AuthConfig
    from api_sentinel.contracts.results import RequestRecord
    from api_sentinel.store.capture import safe_case

    item = case.model_copy(deep=True)
    item.request = RequestRecord(method="GET", path_template="/", body_truncated=truncated)
    captured = safe_case(item)
    payload = build(failure, captured, None, "http://localhost", AuthConfig())
    if truncated:
        assert payload.original_size.total == payload.original_size.body == "unavailable"
    else:  # Nothing was sent, so the total is measured from the other parts.
        assert payload.original_size.body.json_bytes == 0 == payload.original_size.total.json_bytes
    assert captured.request.size == payload.original_size
    item.request = RequestRecord(
        method="POST", path_template="/", body=None, content_type="application/json"
    )
    size = build(failure, item, None, "http://localhost", AuthConfig()).original_size
    assert size.body.model_dump() == {"json_bytes": 4, "nodes": 1, "string_length": 0}
    assert size.total == size.body


@pytest.mark.parametrize("fmt", ["json", "md", "html", "junit", "sarif", "csv"])
def test_run_formats_show_phase_evidence(fmt):
    """F-07, F-11 and F-15: minimization, cleanup, reproduction, link source and label."""
    raw = report.model_copy(deep=True)
    raw.failures[0].minimization = "failed"
    raw.coverage.operations[0].links_exercised = ["explicit a", "inferred b", "user c"]
    raw.phases = [
        PhaseSummary(phase="examples", reproduction={"complete": 0, "incomplete": 0}),
        PhaseSummary(
            phase="stateful",
            stopped="requests",
            reproduction={"complete": 3, "incomplete": 2},
            cleanup={"created": 9, "deleted": 7, "unconfirmed": 4, "failed": 1, "refused": 6},
            stateful_minimization="not achieved",
        ),
        PhaseSummary(
            phase="performance",
            label="controlled measurement, not a load test",
            requests=50,
            duration_seconds=2.0,
            requests_per_second=25.0,
            concurrency=4,
        ),
    ]
    content = report_export(raw, fmt).content
    assert "controlled measurement, not a load test" in content
    if fmt == "json":
        phases = json.loads(content)["phases"][1:]
        assert phases[0]["cleanup"]["unconfirmed"] == 4
        assert phases[0]["reproduction"] == {"complete": 3, "incomplete": 2}
        assert "inferred b" in content and json.loads(content)["failures"][0]["minimization"]
        return
    if fmt == "sarif":
        phases = json.loads(content)["runs"][0]["properties"]["phases"][1:]
        assert phases[0]["cleanup"]["unconfirmed"] == 4
        assert phases[0]["stateful_minimization"] == "not achieved"
        return
    for expected in (
        "unconfirmed leftovers 4",
        "failed deletes 1",
        "3 measured with three replays, 2 incomplete",
        "not achieved",
        "50 requests in 2.00 s at 25.00 req/s, concurrency 4",
    ):
        assert expected in content, expected
    assert "0 measured with three replays, 0 incomplete" not in content
    if fmt != "junit":
        assert all(label in content for label in ("explicit a", "inferred b", "user c"))


def test_size_counts_each_part_without_secret_values():
    """Decision 2: query, path, header and body values, per part and in total."""
    from api_sentinel.contracts.results import RequestRecord
    from api_sentinel.engine.capture import request_size

    request = RequestRecord(
        method="GET",
        path_template="/items/{id}",
        path={"id": "abc"},
        query={"q": "hello", "api_key": "[REDACTED]", "tags": ["x", "[REDACTED]"]},
        headers={"X-Trace": "1234", "Authorization": "[REDACTED]", "X-Api-Key": "visible"},
        cookies={"session": "not counted"},
        body=None,  # Recorded as absent. A record without the field was never captured.
    )
    size = request_size(request)
    assert size.path.model_dump() == {"json_bytes": 12, "nodes": 2, "string_length": 3}
    assert size.query.model_dump() == {"json_bytes": 13, "nodes": 2, "string_length": 5}
    assert size.headers.model_dump() == {"json_bytes": 18, "nodes": 2, "string_length": 4}
    assert size.body.model_dump() == {"json_bytes": 0, "nodes": 0, "string_length": 0}
    assert size.total.model_dump() == {"json_bytes": 43, "nodes": 6, "string_length": 12}
    empty = request_size(RequestRecord(method="GET", path_template="/", body=None))
    assert empty.total.model_dump() == {"json_bytes": 0, "nodes": 0, "string_length": 0}


def test_run_and_failure_exports_keep_the_failure_time():
    """Decision 1: the time of the failing request appears in every readable format."""
    from datetime import UTC, datetime

    moment = datetime(2026, 12, 1, 8, 30, 5, tzinfo=UTC)
    timed = report.model_copy(deep=True)
    for item in timed.failures:
        item.timestamp = moment
    assert timed.failures
    for fmt in ("json", "md", "html", "junit", "sarif", "csv"):
        assert "2026-12-01T08:30:05" in report_export(timed, fmt).content, fmt
    assert "Observed not recorded" in report_export(report, "md").content
    single = example()
    single.failure.timestamp = moment
    for fmt in ("curl", "pytest", "json"):
        assert "2026-12-01T08:30:05" in failure_export(single, fmt).content, fmt


@pytest.mark.parametrize(
    "first,final,smaller",
    [
        ({"query": {"q": "aaaa"}}, {"query": {"q": "a"}}, True),
        ({"path": {"id": "1000"}}, {"path": {"id": "1"}}, True),
        ({"query": {"q": "aa"}, "body": "x"}, {"query": {"q": "a"}, "body": "x"}, True),
        ({"query": {"q": "a"}, "body": "xx"}, {"query": {"q": "aaaa"}, "body": "x"}, True),
        ({"query": {"q": "aaaa"}, "body": "x"}, {"query": {"q": "a"}, "body": "xx"}, False),
        ({"query": {"q": "aa"}}, {"query": {"q": "bb"}}, False),
        # Masking a value on one side only must not look like a smaller input.
        ({"query": {"q": "a" * 20}}, {"query": {"q": "[REDACTED]"}}, False),
        ({"headers": {"Authorization": "a" * 20}}, {"headers": {}}, False),
    ],
)
def test_only_a_strictly_smaller_input_counts_as_shrunk(first, final, smaller):
    from api_sentinel.contracts.results import RequestRecord
    from api_sentinel.engine.capture import shrunk

    records = [RequestRecord(method="GET", path_template="/", **part) for part in (first, final)]
    assert shrunk(*records) is smaller


def test_a_phase_from_an_older_export_still_loads():
    old = {"phase": "positive", "skipped": 1, "withheld_deletes": 3}
    assert PhaseSummary.model_validate(old).skipped == 1
    with pytest.raises(ValidationError):
        PhaseSummary.model_validate({"phase": "positive", "unknown": 1})


def test_exported_specification_keeps_secret_named_schemas():
    """An exported case carries the document a replay needs, so its schemas must survive."""
    text = {"type": "string"}
    schemes = {"key": {"type": "apiKey", "in": "header", "name": "X-API-Key"}}
    body = {"type": "object", "properties": {"password": text, "api_key": text}}
    document = {
        "openapi": "3.0.3",
        "info": {"title": "T", "version": "1"},
        "components": {"securitySchemes": schemes, "schemas": {"token": body}},
        "paths": {},
    }
    item = build(failure, case, None, "http://127.0.0.1", AuthConfig(kind="none"))
    item.specification = document
    content = failure_export(item, "json").content
    assert ReplayCase.model_validate_json(content).specification == document


def test_reports_show_every_volatile_path_with_its_source_and_hidden_changes():
    """R-35. The JSON must also satisfy the published schema."""
    compared = comparison.model_copy(
        update={
            "volatile_paths": [
                VolatilePath(
                    path="/own",
                    source="configured",
                    value_changes=2,
                    type_changes=1,
                    presence_changes=1,
                ),
                VolatilePath(path="/nonce", source="detected"),
                VolatilePath(path=f"/{SCRIPT}/*/id", source="heuristic", value_changes=1),
                VolatilePath(path="", source="heuristic", value_changes=1),
            ]
        }
    )
    exported = {
        fmt: report_export(report, fmt, comparisons=[compared]).content
        for fmt in ("json", "md", "html")
    }
    (data,) = json.loads(exported["json"])["comparisons"]
    jsonschema.validate(data, RegressionReport.model_json_schema())
    assert data["volatile_paths"][:2] == [
        {
            "path": "/own",
            "source": "configured",
            "value_changes": 2,
            "type_changes": 1,
            "presence_changes": 1,
        },
        {
            "path": "/nonce",
            "source": "detected",
            "value_changes": 0,
            "type_changes": 0,
            "presence_changes": 0,
        },
    ]
    start = exported["md"].index("- Ignored as volatile")
    lines = exported["md"][start:].splitlines()
    assert lines[:3] == [
        "- Ignored as volatile (4)",
        "  - /own · configured · hid 4 changes (2 value, 1 type, 1 presence)",
        "  - /nonce · detected · hid 0 changes",
    ]
    assert lines[4] == "  - (whole body) · heuristic · hid 1 change (1 value)"
    assert "<summary>Ignored as volatile (4)</summary>" in exported["html"]
    assert (
        "<li><code>/own</code> · configured · hid 4 changes (2 value, 1 type, 1 presence)</li>"
        in exported["html"]
    )
    assert all("<script" not in exported[fmt] for fmt in ("md", "html"))


def test_an_older_comparison_reports_its_volatile_paths_as_unknown():
    """R-35. The fixture has no recorded paths, like a comparison stored before the change."""
    assert comparison.volatile_paths is None
    for fmt in ("md", "html"):
        content = report_export(report, fmt, comparisons=[comparison]).content
        assert "Ignored as volatile unknown (this comparison was stored before" in content
    data = json.loads(report_export(report, "json", comparisons=[comparison]).content)
    assert data["comparisons"][0]["volatile_paths"] is None


# I-33: a placeholder variable must never be one the tool itself reads.


def variables_the_tool_reads():
    """Collected from the source: whole literals, and the keys given to `choose`."""
    found, built = set(), []
    for path in (Path(__file__).resolve().parents[3] / "src").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        found |= set(re.findall(r"""["'](API_SENTINEL_[A-Z0-9_]+)["']""", source))
        nodes = list(ast.walk(ast.parse(source)))
        loops = {}
        for node in nodes:
            if isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple):
                pair = isinstance(node.target, ast.Tuple)
                name = node.target.elts[0] if pair else node.target
                values = [item.elts[0] if pair else item for item in node.iter.elts]
                # Loops over other things, such as variables, are not lists of keys.
                if all(isinstance(value, ast.Constant) for value in values):
                    loops[name.id] = [value.value for value in values]
        for node in nodes:
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "choose":
                key = node.args[1]
                keys = [key.value] if isinstance(key, ast.Constant) else loops[key.id]
                found |= {f"API_SENTINEL_{key.upper()}" for key in keys}
            elif isinstance(node, ast.JoinedStr) and "API_SENTINEL_" in ast.unparse(node):
                built.append(path.name)
    # A second place that builds a variable name would need collecting here too.
    assert built == ["configuration.py"]
    return found


def test_every_variable_the_tool_reads_is_reserved():
    assert variables_the_tool_reads() == RESERVED_VARIABLES


def test_no_export_names_a_variable_the_tool_reads():
    # One masked query parameter per reserved name, then one configured API key called "token".
    names = [variable.removeprefix("API_SENTINEL_").lower() for variable in RESERVED_VARIABLES]
    original = case.model_copy(deep=True)
    original.request.headers = {}
    original.request.query = dict.fromkeys(names, "[REDACTED]")
    auth = AuthConfig(kind="api_key", location="query", name="token", values={"key": "session:a"})
    item = build(failure, original, None, "http://127.0.0.1:8750", auth)

    whole = report.model_copy(deep=True)
    whole.run.config.auth = auth
    curl = failure_export(item, "curl", auth)
    for content in (curl.content, report_export(whole, "curl", cases=[item]).content):
        used = set(re.findall(r"\$\{(\w+):\?", content))
        assert len(used) == len(names) and not used & RESERVED_VARIABLES
        assert "# Set API_SENTINEL_TOKEN_CREDENTIAL to " in content
    pytest_file = failure_export(item, "pytest", auth)
    for content in (pytest_file.content, report_export(whole, "pytest", cases=[item]).content):
        (table,) = re.findall(r"^VARIABLES = (.+)$", content, re.MULTILINE)
        used = set(ast.literal_eval(table).values())
        assert len(used) == len(names) and not used & RESERVED_VARIABLES
    assert list(curl.placeholders) == ["API_SENTINEL_TOKEN_CREDENTIAL"]


@pytest.mark.parametrize(
    "auth,scheme",
    [
        ({"kind": "bearer", "values": {"token": "session:a"}}, "Bearer "),
        ({"kind": "basic", "values": {"username": "session:a", "password": "session:b"}}, "Basic "),
        ({"kind": "headers", "values": {"Authorization": "session:a"}}, ""),
        (
            {"kind": "api_key", "location": "header", "name": "Authorization",
             "values": {"key": "session:a"}},
            "",
        ),
    ],
)  # fmt: skip
def test_an_authorization_export_reads_its_own_variable(auth, scheme, tmp_path, monkeypatch):
    original = case.model_copy(deep=True)
    original.request.headers = {}
    configured = AuthConfig.model_validate(auth)
    item = build(failure, original, None, "http://127.0.0.1:8750", configured)
    exported = failure_export(item, "curl", configured)
    assert "${API_SENTINEL_AUTHORIZATION:?" in exported.content
    assert list(exported.placeholders) == ["API_SENTINEL_AUTHORIZATION"]

    file = tmp_path / "test_repro.py"
    file.write_text(failure_export(item, "pytest", configured).content)
    generated = runpy.run_path(str(file))
    monkeypatch.delenv("API_SENTINEL_TOKEN", raising=False)
    monkeypatch.setenv("API_SENTINEL_AUTHORIZATION", "placeholder-value")
    (request,) = generated["CASES"]
    header = generated["credential"](
        "Authorization", request["headers"]["Authorization"], request["authorization_scheme"]
    )
    assert header == scheme + "placeholder-value"


# I-35: a header name masks that key in captured data, never a field of a record.

URL = "http://127.0.0.1:8750"


@pytest.mark.parametrize("name", ["Seed", "seed"])
def test_a_header_named_like_the_seed_masks_only_its_value(name):
    original = case.model_copy(deep=True)
    original.request.headers = {name: CUSTOM}
    auth = AuthConfig(kind="headers", values={name: "session:local"})
    item = build(failure, original, None, URL, auth, {"responses": {"200": {}}})
    assert item.case.request.headers == {name: "[REDACTED]"}

    whole = report.model_copy(deep=True)
    whole.run.config.auth = auth
    exports = {fmt: failure_export(item, fmt, auth).content for fmt in ("json", "curl", "pytest")}
    for fmt in ("json", "md", "html", "junit", "sarif", "csv", "curl", "pytest"):
        exports[f"report {fmt}"] = report_export(whole, fmt, cases=[item]).content
    assert not [fmt for fmt, content in exports.items() if CUSTOM in content]
    assert json.loads(exports["json"])["failure"]["seed"] == failure.seed
    assert json.loads(exports["report json"])["run"]["config"]["seed"] == whole.run.config.seed


def record_field_names(model, found=None, seen=None):
    """Every field name of a contract and of the contracts inside it."""
    found, seen = (set(), set()) if found is None else (found, seen)
    if model in seen:
        return found
    seen.add(model)
    for name, field in model.model_fields.items():
        found.add(field.alias or name)
        pending = [field.annotation]
        while pending:
            annotation = pending.pop()
            pending.extend(get_args(annotation))
            if isinstance(annotation, type) and issubclass(annotation, BaseModel):
                record_field_names(annotation, found, seen)
    return found


def test_no_record_field_is_masked_by_a_header_name():
    records = [report, failure, case, comparison, diff]
    names = set().union(*(record_field_names(type(record)) for record in records))
    # Names under which a record keeps its own counts.
    names |= {"complete", "incomplete", "created", "deleted", "failed", "unconfirmed"}
    counted = report.model_copy(deep=True)
    counted.phases = [
        PhaseSummary(
            phase="stateful",
            reproduction={"complete": 2, "incomplete": 1},
            cleanup={"created": 3, "deleted": 3},
        )
    ]
    records[0] = counted
    plain = [redact_record(record) for record in records]
    with credential_scope(headers=names):
        assert [redact_record(record) for record in records] == plain
    assert {"seed", "status", "method", "total", "explanation"} <= names
