"""Step 3M smoke step 1: the correct bookstore must not report input acceptance defects."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
import schemathesis as st
from schemathesis.core.transport import Response
from typer.testing import CliRunner

from api_sentinel.cli import main
from api_sentinel.cli.output import read_report
from api_sentinel.contracts.config import Checks
from api_sentinel.contracts.results import CheckResult
from api_sentinel.engine.checks import check
from api_sentinel.engine.orchestrator import replay_cases
from api_sentinel.engine.phases.stateful import verify
from api_sentinel.store.repo import Repository
from tests.fixtures.mock_data import case as stored_case
from tests.fixtures.mock_data import config as run_config

integer = {"type": "integer", "minimum": 1, "maximum": 9}
SPEC = {
    "openapi": "3.0.3",
    "info": {"title": "Acceptance", "version": "1"},
    "components": {
        "securitySchemes": {
            "key": {"type": "apiKey", "in": "header", "name": "X-Key"},
            "token": {"type": "http", "scheme": "bearer"},
        }
    },
    "paths": {
        "/items/{id}": {
            "get": {
                "operationId": "item",
                "security": [{"key": []}],
                "parameters": [
                    {
                        "name": "X-Key",
                        "in": "header",
                        "required": True,
                        "schema": {"type": "string", "minLength": 1},
                    },
                    {"name": "id", "in": "path", "required": True, "schema": integer},
                    {"name": "page", "in": "query", "schema": integer},
                ],
                "responses": {
                    "200": {"description": "ok"},
                    "400": {"description": "bad"},
                    "404": {"description": "missing"},
                },
            }
        },
        "/guarded": {
            "get": {
                "operationId": "guarded",
                "security": [{"key": []}],
                "responses": {"200": {"description": "ok"}, "401": {"description": "denied"}},
            }
        },
        "/other-scheme": {
            "get": {
                "operationId": "otherScheme",
                "security": [{"token": []}],
                "responses": {"200": {"description": "ok"}, "401": {"description": "denied"}},
            }
        },
        "/strict": {
            "get": {
                "operationId": "strict",
                "parameters": [{"name": "n", "in": "query", "required": True, "schema": integer}],
                "responses": {"200": {"description": "ok"}, "400": {"description": "bad"}},
            }
        },
    },
}


@pytest.fixture
def target():
    """Correct for /items. /strict accepts text and refuses 7. /guarded refuses its own key."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            url = urlsplit(self.path)
            if url.path in ("/guarded", "/other-scheme"):
                status = 401  # Refuses whatever is sent, the right key included.
            elif url.path == "/strict":
                status = 400 if parse_qs(url.query).get("n") == ["7"] else 200
            else:
                text = url.path.removeprefix("/items/")
                pages = parse_qs(url.query, keep_blank_values=True).get("page", [])
                good = all(len(value) == 1 and value in "123456789" for value in [text, *pages])
                status = 200 if good else 400  # Unknown query parameters are ignored.
                if text == "3":
                    status = 404  # A valid identifier that does not exist.
                if self.headers.get("X-Key") != "local-test-key":
                    status = 401
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}"
        server.shutdown()


def test_acceptance_verdicts_follow_what_was_sent(target, tmp_path, monkeypatch):
    """F-05: overwritten credentials, harmless headers and unknown ids are not defects."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "acceptance.db"))
    monkeypatch.setenv("ITEM_KEY", "local-test-key")
    (tmp_path / "spec.json").write_text(json.dumps(SPEC))
    (tmp_path / "sentinel.toml").write_text(
        '[auth]\nkind = "api_key"\nlocation = "header"\nname = "X-Key"\n'
        '[auth.values]\nkey = "env:ITEM_KEY"\n'
        "[limits]\nrate_limit_rps = 200\nmax_examples_per_op = 40\n"
    )
    result = CliRunner().invoke(
        main.app,
        ["test", "spec.json", "--base-url", target, "--strategies", "positive,negative,boundary"]
        + ["--seed", "5", "--report-dir", "out", "--save"],
    )
    assert result.exit_code == 1, (result.output, result.exception)
    report = read_report(tmp_path / "out" / "run.json")
    found = {(f.operation_id, f.check_name) for f in report.failures}
    assert ("item", "negative_data_rejection") not in found
    assert ("item", "positive_data_acceptance") not in found
    assert ("strict", "negative_data_rejection") in found
    assert ("strict", "positive_data_acceptance") in found
    assert ("guarded", "positive_data_acceptance") in found
    assert ("otherScheme", "positive_data_acceptance") not in found, "no bearer token configured"
    (guarded,) = [f for f in report.failures if f.operation_id == "guarded"][:1]
    assert guarded.reproducibility == "deterministic", "replays must judge the 401 the same way"

    repo = Repository.open()  # The exported corpus is a sample, the store has every case.
    try:
        cases = repo.cases(report.run.id)
    finally:
        repo.engine.dispose()
    unjudged = [
        c
        for c in cases
        if c.operation_id == "item"
        and c.phase != "replay"
        and verdicts(c) == {"positive_data_acceptance": "skip", "negative_data_rejection": "skip"}
    ]
    # A negative case that credentials made valid, and a valid unknown id the library excludes.
    chosen = [
        next(c for c in unjudged if (c.kind, c.response.status) == expected)
        for expected in (("negative", 200), ("positive", 404))
    ]
    for again in replay_cases(report.run.config, chosen, SPEC):
        assert set(verdicts(again).values()) == {"skip"}, "replays must keep the verdict"

    malformed = [c for c in cases if c.phase == "boundary" and c.request.body is None]
    malformed = [c for c in malformed if c.request.content_type is not None]
    assert malformed, "coverage sends malformed content types without a body"
    again = replay_cases(report.run.config, malformed, SPEC)
    assert [c.request.content_type for c in again] == [c.request.content_type for c in malformed]


def verdicts(case):
    return {
        k.name: k.result
        for k in case.checks
        if k.name in ("positive_data_acceptance", "negative_data_rejection")
    }


@pytest.mark.parametrize("status,result", [(400, "fail"), (422, "fail"), (404, "pass")])
def test_replayed_valid_input_accepts_the_library_refusals(status, result):
    """A rebuilt case has no metadata. It must not be harsher than the generated one."""
    case = st.openapi.from_dict(SPEC)["/strict"]["GET"].Case(query={"n": 1})
    request = requests.Request("GET", "http://localhost/strict").prepare()
    reply = Response(status, {}, b"", request, 0, True)
    (check_result,) = check(
        case,
        reply,
        Checks(enabled=["positive_data_acceptance"]),
        {},
        {},
        negative=False,
        anonymous=False,
        operation_id="strict",
    )
    assert check_result.result == result


@pytest.mark.parametrize("status,result", [(404, "skip"), (410, "skip"), (200, "pass")])
def test_read_after_delete_is_not_a_rejected_request(status, result):
    config = run_config.model_copy(deep=True)
    config.strategies.stateful.options = {"crud": {"read": "item", "delete": "drop"}}
    checks = [
        CheckResult(name="positive_data_acceptance", result="pass" if status == 200 else "fail")
    ]
    record = stored_case.model_copy(
        update={
            "operation_id": "item",
            "response": stored_case.response.model_copy(update={"status": status}),
            "checks": checks,
        }
    )
    verify(config, record, "drop")
    assert record.checks[0].result == result
