import ast
import json
import shlex
import xml.etree.ElementTree as xml

import pytest

from api_sentinel.contracts.config import AuthConfig
from api_sentinel.contracts.results import Report
from api_sentinel.reports.render import failure_export, report_export
from api_sentinel.reports.reproduction import ReplayCase, build
from api_sentinel.security.redact import credential_scope
from tests.fixtures.mock_data import case, failure, report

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
    if fmt == "json":
        safe = Report.model_validate_json(exported.content)
        assert safe.run.id == report.run.id
        assert safe.run.config.engine_versions == {"hypothesis": "pinned"}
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
        output = failure_export(item, fmt).content
    assert all(value not in output for value in (SECRET, PRIVATE, CUSTOM))
    if fmt == "json":
        payload = ReplayCase.model_validate_json(output)
        assert payload.minimized_size["json_bytes"] < payload.original_size["json_bytes"]
        assert payload.case.request.body["password"] == "[REDACTED]"
    elif fmt == "curl":
        assert "${API_SENTINEL_TOKEN" in output and "${API_SENTINEL_X_PRIVATE_CUSTOM" in output
        assert "/books/item%20%2F%20%23" in output
        assert "--url-query +limit=1" in output
        assert "--data-raw" in shlex.split(output)
    else:
        ast.parse(output)
        assert "status_code" in output
        assert "follow_redirects=False" in output


def test_curl_literal_at_sign_and_shell_metacharacters():
    item = example()
    item.case.request.body = "@untrusted $(ignored)"
    parts = shlex.split(failure_export(item, "curl").content)
    assert parts[parts.index("--data-raw") + 1] == "@untrusted $(ignored)"
    assert "--data-binary" not in parts


def test_truncated_case_is_descriptive_only():
    item = example()
    item.case.request.body_truncated = True
    assert '"body_truncated": true' in failure_export(item, "json").content
    with pytest.raises(ValueError, match="truncated"):
        failure_export(item, "curl")
    for fmt in ("curl", "pytest"):
        assert report_export(report, fmt, cases=[item]).content.startswith(
            "# Unavailable request captures: 1"
        )


def test_generated_pytest_asserts_the_captured_check_on_loopback(tmp_path):
    import http.server
    import os
    import runpy
    from threading import Thread

    from jsonschema.exceptions import ValidationError

    class Fixture(http.server.BaseHTTPRequestHandler):
        status = 500

        def do_GET(self):
            self.send_response(self.status)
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
            finally:
                server.shutdown()
                thread.join()
    finally:
        if previous is not None:
            os.environ["API_SENTINEL_BASE_URL"] = previous
