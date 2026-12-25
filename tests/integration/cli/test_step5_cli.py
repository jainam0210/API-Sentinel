"""Step 5 hands-on CLI issues. Each section names its ISSUES.md identifier."""

import json
import re
import socket
import sqlite3
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import monotonic

import pytest
import typer
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from api_sentinel.analysis.grouping import minimization_reason
from api_sentinel.analysis.preflight import assess
from api_sentinel.cli import main
from api_sentinel.cli.configuration import config_for
from api_sentinel.cli.output import read_report, summary
from api_sentinel.cli.progress import Progress
from api_sentinel.contracts.config import WRITABLE, full_url
from api_sentinel.contracts.record_keys import RECORD_KEYS
from api_sentinel.contracts.results import RunSummary
from api_sentinel.engine.orchestrator import _snapshot
from api_sentinel.security.redact import always_sensitive, credential_scope
from api_sentinel.server.app import create_app
from api_sentinel.server.ingestion import registry
from api_sentinel.store.repo import Repository
from tests.fixtures.mock_data import case as case_record
from tests.fixtures.mock_data import config as mock_config
from tests.fixtures.mock_data import report as mock_report

ITEM = {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}
OK = {"200": {"description": "OK"}, "401": {"description": "No"}, "422": {"description": "Bad"}}
SPEC = {
    "openapi": "3.0.3",
    "info": {"title": "Shop", "version": "1"},
    "components": {
        "securitySchemes": {
            "Token": {"type": "http", "scheme": "bearer"},
            "Key": {"type": "apiKey", "in": "header", "name": "X-API-Key"},
        }
    },
    "paths": {
        "/items": {
            "get": {"operationId": "listItems", "responses": OK},
            "post": {
                "operationId": "addItem",
                "security": [{"Key": []}],
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {"schema": ITEM}},
                },
                "responses": OK,
            },
        },
        "/items/{id}": {
            "delete": {
                "operationId": "dropItem",
                "parameters": [
                    {"in": "path", "name": "id", "required": True, "schema": {"type": "integer"}}
                ],
                "responses": OK,
            }
        },
        "/me": {"get": {"operationId": "me", "security": [{"Token": []}], "responses": OK}},
    },
}


@pytest.fixture
def shop():
    """A local API that enforces its security and records every request line and its headers."""
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            calls.append((self.command, self.path, dict(self.headers)))
            refused = (self.path == "/me" and "Authorization" not in self.headers) or (
                self.command == "POST" and "X-API-Key" not in self.headers
            )
            self.send_response(401 if refused else 200)
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_HEAD = reply

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}", calls
        server.shutdown()


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "step5.db"))
    (tmp_path / "spec.json").write_text(json.dumps(SPEC))
    (tmp_path / "sentinel.toml").write_text(
        "seed = 7\n[limits]\nmax_examples_per_op = 3\nrate_limit_rps = 200\n"
    )
    return tmp_path


def invoke(*args):
    return CliRunner().invoke(main.app, [str(item) for item in args])


def run(workspace, url, *extra, code=0, name="out"):
    result = invoke(
        "test",
        "spec.json",
        "--base-url",
        url,
        "--report-dir",
        name,
        "--format",
        "json",
        "--fail-on",
        "server-error",
        *extra,
    )
    assert result.exit_code == code, (result.output, result.exception)
    return result, read_report(workspace / name / "run.json")


# I-28


def test_loopback_urls_send_writes_by_default(shop, workspace):
    url, calls = shop
    _, report = run(workspace, url, "--strategies", "positive")
    assert {method for method, _, _ in calls} == {"GET", "POST", "DELETE"}
    assert "TRACE" not in report.run.config.target.allowed_methods
    assert report.run.config.target.allow_private_network
    assert not [line for line in report.limitations if line.startswith("Skipped")]


@pytest.mark.parametrize("save", [False, True])
def test_skipped_and_unauthorised_operations_are_limitations(shop, workspace, save):
    url, calls = shop
    (workspace / "sentinel.toml").write_text(
        'seed = 7\n[target]\nallowed_methods = ["GET"]\n[limits]\nmax_examples_per_op = 3\n'
        "rate_limit_rps = 200\n"
    )
    _, report = run(
        workspace, url, "--strategies", "positive,negative", *(["--save"] if save else [])
    )
    assert {method for method, _, _ in calls} == {"GET"}
    text = "\n".join(report.limitations)
    assert "Skipped addItem (POST /items): the target does not allow POST." in text
    assert "Skipped dropItem (DELETE /items/{id}): the target does not allow DELETE." in text
    assert "me (GET /me) requires Bearer auth, which is not configured" in text
    for strategy in ("positive", "negative"):
        assert (
            f"Strategy {strategy} could not run on 3 operations "
            "(method not allowed: 2; authentication not configured: 1)." in report.limitations
        )
    assert [item.code for item in report.run.warnings] == [
        "method_not_allowed",
        "auth_not_configured",
    ]
    assert report.run.warnings[0].operation_ids == ["addItem", "dropItem"]


@pytest.mark.parametrize("save", [False, True])
def test_explicit_operation_exclusions_are_listed_with_a_reason(shop, workspace, save):
    url, calls = shop
    with (workspace / "sentinel.toml").open("a") as settings:
        settings.write('[selection]\nexclude = ["dropItem"]\n')
    result, report = run(workspace, url, "--strategies", "positive", *(["--save"] if save else []))
    assert {method for method, _, _ in calls} == {"GET", "POST"}
    line = 'Skipped dropItem (DELETE /items/{id}): excluded by selection: exclude "dropItem".'
    assert [item for item in report.limitations if item.startswith("Skipped")] == [line]
    assert f"Not tested:\n  {line}\n" in result.stdout
    assert "method_not_allowed" not in [item.code for item in report.run.warnings]
    if save:
        # What the run results page is given.
        repo = Repository.open()
        try:
            assert line in repo.report(report.run.id).limitations
        finally:
            repo.engine.dispose()


@pytest.mark.parametrize(
    "selection,rule",
    [
        ({"exclude": ["DELETE *"]}, 'exclude "DELETE *"'),
        ({"operation_ids": ["listItems", "addItem", "me"]}, "not in operation_ids"),
        ({"tags": ["shop"]}, "no tag in tags (shop)"),
        ({"methods": ["GET", "POST"]}, "DELETE not in methods (GET, POST)"),
        ({"path_glob": "/[!i]*"}, 'path does not match path_glob "/[!i]*"'),
    ],
)
def test_every_selection_rule_names_itself(selection, rule):
    # The target refuses DELETE as well: the operation is still listed once, by its selection rule.
    config = config_for(
        {"selection": selection, "target": {"allowed_methods": ["GET", "POST"]}},
        base_url="http://127.0.0.1:8081",
    )
    limitations = assess(config, registry(SPEC), {}).limitations
    assert [line for line in limitations if "dropItem" in line] == [
        f"Skipped dropItem (DELETE /items/{{id}}): excluded by selection: {rule}."
    ]


def test_a_production_loopback_target_stays_read_only(shop, workspace):
    url, calls = shop
    (workspace / "sentinel.toml").write_text(
        '[target]\nenv_kind = "production"\nallow_private_network = true\n[limits]\nmax_examples_per_op = 2\n'
    )
    run(workspace, url, "--strategies", "positive")
    assert {method for method, _, _ in calls} == {"GET"}


# I-01


def closed_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


@pytest.mark.parametrize("save", [False, True])
def test_an_unreachable_target_stops_at_the_first_connection(workspace, save):
    url = f"http://127.0.0.1:{closed_port()}"
    # At the default rate every case would take half a second, so a run that goes on is slow.
    (workspace / "sentinel.toml").write_text("[limits]\nrate_limit_rps = 2\n")
    start = monotonic()
    result = invoke(
        "test", "spec.json", "--base-url", url, "--strategies", "positive,negative",
        *(["--save"] if save else []),
    )  # fmt: skip
    assert result.exit_code == 3, (result.output, result.exception)
    assert f"target unreachable: {url}/" in result.stderr
    assert monotonic() - start < 8
    if save:
        repo = Repository.open()
        try:
            (stored,) = repo.runs(None)
            assert stored.status == "error" and stored.cases == 1
            events, _ = repo.events(stored.id, 0)
            assert events[-1].type == "run_error"
            assert events[-1].payload["reason"] == f"target unreachable: {url}/"
        finally:
            repo.engine.dispose()


def test_an_unresolvable_host_is_unreachable(workspace):
    result = invoke(
        "test", "spec.json", "--base-url", "http://nowhere.invalid", "--i-am-authorized"
    )
    assert result.exit_code == 3, (result.output, result.exception)
    assert "target unreachable: http://nowhere.invalid/" in result.stderr


def test_a_connection_that_hangs_up_does_not_stop_the_run(workspace):
    """Only a target that was never connected to is unreachable."""

    class Silent(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def hang_up(self):
            self.close_connection = True

        do_GET = do_POST = do_DELETE = hang_up

    with ThreadingHTTPServer(("127.0.0.1", 0), Silent) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        _, report = run(workspace, url, "--strategies", "positive", "--max-examples", "1", code=3)
        server.shutdown()
    assert report.run.status == "completed" and report.run.cases > 1


# I-02


def test_progress_reports_phase_operation_and_counts_on_stderr(shop, workspace):
    url, _ = shop
    result, report = run(workspace, url, "--strategies", "positive")
    assert "[positive] started" in result.stderr
    assert re.search(r"\[positive\] listItems: \d+ cases?, 0 failures", result.stderr)
    assert f"[deletes] done: {report.run.cases} cases, 0 failures" in result.stderr
    assert "[positive]" not in result.stdout

    quiet, _ = run(workspace, url, "--strategies", "positive", "--quiet", name="quiet")
    assert "[positive]" not in quiet.stderr


def test_progress_paces_lines_and_counts_failures():
    lines, now = [], [0.0]
    progress = Progress(lines.append, lambda: now[0])

    def case(operation, at, phase="positive"):
        now[0] = at
        progress("case_done", {"operation_id": operation, "phase": phase})

    case("a", 0.0)
    case("a", 0.5)  # same operation, too soon
    case("b", 0.6)  # new operation
    case("c", 0.7)  # new operation, too soon
    progress("failure", {})
    case("c", 3.0)  # heartbeat
    case("d", 3.5, "performance")  # performance is paced by time only
    assert lines == [
        "[positive] a: 1 case, 0 failures",
        "[positive] b: 3 cases, 0 failures",
        "[positive] c: 5 cases, 1 failure",
    ]


# I-03


def test_every_argument_and_option_has_help_with_an_example():
    commands = typer.main.get_command(main.app).commands
    assert set(commands) == {
        "validate", "inspect", "test", "diff", "replay", "replay-sequence", "compare",
        "report", "serve", "perf", "gc",
    }  # fmt: skip
    missing = [
        f"{name} {param.name}"
        for name, command in commands.items()
        for param in command.params
        if "Example:" not in (param.help or "")
    ]
    assert not missing
    test = {param.name: param.help for param in commands["test"].params}
    for value in ("stateful", "performance", "boundary"):
        assert value in test["strategies"]
    for value in ("server-error", "regression", "invariant"):
        assert value in test["fail_on"]
    assert "sarif" in test["format"] and "bearer:env:" in test["auth"]
    shown = invoke("test", "--help")
    assert shown.exit_code == 0 and "Example:" in shown.stdout


# I-04


@pytest.mark.parametrize(
    "auth,expected",
    [
        ("api_key:header:X-API-Key:env:STEP5_KEY", {"X-API-Key": "step5-secret-key"}),
        (
            "basic:env:STEP5_USER:env:STEP5_KEY",
            {"Authorization": "Basic c3RlcDUtdXNlcjpzdGVwNS1zZWNyZXQta2V5"},
        ),
    ],
)
def test_auth_accepts_api_key_and_basic(shop, workspace, monkeypatch, auth, expected):
    url, calls = shop
    monkeypatch.setenv("STEP5_KEY", "step5-secret-key")
    monkeypatch.setenv("STEP5_USER", "step5-user")
    result = invoke(
        "test", "spec.json", "--base-url", url, "--auth", auth, "--strategies", "positive",
        "--report-dir", "auth", "--fail-on", "server-error",
    )  # fmt: skip
    assert result.exit_code == 0, (result.output, result.exception)
    sent = [headers for _, _, headers in calls]
    assert any(expected.items() <= headers.items() for headers in sent)
    assert "step5-secret-key" not in (workspace / "auth" / "run.json").read_text()


@pytest.mark.parametrize(
    "value",
    ["step5-raw-secret", "api_key:body:X:env:K", "api_key:header::env:K", "basic:env:ONLY_USER"],
)
def test_an_unsupported_auth_value_points_to_the_examples_without_echoing(workspace, value):
    result = invoke("test", "spec.json", "--base-url", "http://127.0.0.1:1", "--auth", value)
    assert result.exit_code == 2
    assert "examples/bookstore.toml" in result.stderr
    assert "api_key:<header|query|cookie>:<NAME>:env:VAR" in result.stderr
    assert value not in result.output


# I-06 and I-07


def test_runs_carry_a_label_target_url_strategies_and_spec_label(shop, workspace):
    url, _ = shop
    _, report = run(workspace, url, "--strategies", "positive,boundary", "--save",
                    "--label", "after fix 42")  # fmt: skip
    assert report.run.base_url == url and report.run.target_name
    assert report.run.strategies == ["positive", "boundary"]
    assert report.run.label == report.run.config.label == "after fix 42"
    repo = Repository.open()
    try:
        with TestClient(create_app(repo), base_url="http://127.0.0.1") as client:
            (listed,) = client.get("/api/v1/runs").json()
            detail = client.get(f"/api/v1/runs/{listed['id']}").json()
    finally:
        repo.engine.dispose()
    for row in (listed, detail):
        assert row["base_url"] == url and row["label"] == "after fix 42"
        assert row["target_name"] == report.run.target_name
        assert row["strategies"] == ["positive", "boundary"] and row["spec_label"] == "cli"


@pytest.mark.parametrize(
    "configured,shown",
    [
        ("http://example.test", "http://example.test:80"),
        ("https://example.test/api/", "https://example.test:443/api"),
        ("http://[::1]:8081", "http://[::1]:8081"),
    ],
)
def test_base_urls_always_show_the_port(configured, shown):
    from pydantic import HttpUrl

    assert full_url(HttpUrl(configured)) == shown


def test_the_run_snapshot_copies_masked_values_into_the_listed_fields():
    config = mock_config.model_copy(deep=True)
    config.target.name = "shop step5-canary-value"
    config.label = "step5-canary-value again"
    summary = RunSummary(
        id="run",
        config=config,
        spec_sha256="0",
        environment={},
        status="running",
        cases=0,
        failures=0,
        unique_groups=0,
    )
    assert summary.target_name == "shop step5-canary-value"
    with credential_scope(values=["step5-canary-value"]):
        masked = _snapshot(summary)
    assert "step5-canary-value" not in masked.model_dump_json()


# I-10 and I-14


def test_the_cli_warns_before_the_run(shop, workspace):
    url, _ = shop
    (workspace / "sentinel.toml").write_text(
        '[target]\nallowed_methods = ["GET"]\n[limits]\nmax_examples_per_op = 2\n'
        "max_requests_total = 100\nrate_limit_rps = 2\nmax_run_seconds = 20\n"
    )
    result, _ = run(workspace, url, "--strategies", "examples", "--quiet")
    assert "Warning: 2 operations will be skipped" in result.stderr
    assert "Warning: 100 requests at 2 per second need about 50 s" in result.stderr
    assert "Warning: 1 operation requires Bearer auth" in result.stderr


@pytest.mark.parametrize(
    "toml,methods,rate",
    [
        ("", ["GET", "HEAD", "OPTIONS"], 2),
        ('[target]\nenv_kind = "test"\n', WRITABLE, 20),
    ],
)
def test_a_remote_url_is_only_written_to_once_classified(toml, methods, rate):
    settings = tomllib.loads(toml)
    config = config_for(settings, base_url="http://api.example.test", authorized=True)
    assert config.target.allowed_methods == methods
    assert config.limits.rate_limit_rps == rate


def test_a_loopback_url_gets_the_local_defaults():
    config = config_for({}, base_url="http://127.0.0.1:8081")
    assert config.target.env_kind == "local" and config.target.allow_private_network
    assert config.target.allowed_methods == WRITABLE
    assert config.limits.rate_limit_rps == 20


# I-12


@pytest.mark.parametrize("value", ["bearer:step5-canary", "api_key:header:X:plain:step5-canary"])
def test_the_cli_says_how_to_write_a_reference(workspace, value):
    result = invoke("test", "spec.json", "--base-url", "http://127.0.0.1:1", "--auth", value)
    assert result.exit_code == 2
    assert "auth.values: Use env:VARIABLE or session:ID" in result.stderr
    assert "canary" not in result.output


# I-15


@pytest.mark.parametrize(
    "phase,kwargs,expected",
    [
        ("positive", {"succeeded": True}, "a smaller request fails the same way"),
        ("stateful", {}, "a stateful step: it depends on the requests before it"),
        ("boundary", {}, "a boundary case: one deliberate value, sent as generated"),
        ("positive", {"attempted": True}, "nothing to shrink: no body, path or query values"),
    ],
)
def test_minimization_reasons(phase, kwargs, expected):
    record = case_record.model_copy(deep=True, update={"phase": phase})
    record.request.body, record.request.path, record.request.query = None, {}, {}
    flags = {"succeeded": False, "attempted": False, "discarded": False, **kwargs}
    assert minimization_reason(record, "not_a_server_error", **flags) == expected


def test_minimization_reasons_for_a_request_with_values():
    record = case_record.model_copy(deep=True, update={"phase": "positive"})
    record.request.body = {"name": "x"}
    flags = {"succeeded": False, "attempted": True, "discarded": False}
    assert minimization_reason(record, "x", **flags) == "no smaller failing request was found"
    flags["discarded"] = True
    assert "no longer fails" in minimization_reason(record, "x", **flags)


@pytest.mark.parametrize(
    "discarded,expected",
    [
        (False, "no smaller failing request was found"),
        (True, "the smaller request found no longer fails this check"),
    ],
)
@pytest.mark.parametrize("values", [{"path": {"id": 7}}, {"query": {"page": 2}}], ids=str)
def test_bodyless_requests_with_path_or_query_get_a_shrink_reason(values, discarded, expected):
    record = case_record.model_copy(deep=True, update={"phase": "positive"})
    request = record.request
    request.body, request.path, request.query = None, {}, {}
    for name, value in values.items():
        setattr(request, name, value)
    assert record.response is not None
    reason = minimization_reason(
        record, "not_a_server_error", succeeded=False, attempted=True, discarded=discarded
    )
    assert reason == expected


@pytest.mark.parametrize("save", [False, True])
def test_every_failure_says_why_it_was_or_was_not_minimised(workspace, save):
    class Broken(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def fail(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()

        do_GET = do_POST = do_DELETE = fail

    with ThreadingHTTPServer(("127.0.0.1", 0), Broken) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        _, report = run(
            workspace,
            f"http://127.0.0.1:{server.server_port}",
            "--strategies",
            "positive,boundary",
            *(["--save"] if save else []),
            code=1,
        )
        server.shutdown()
    reasons = {(f.operation_id, f.minimization_reason) for f in report.failures}
    assert ("listItems", "nothing to shrink: no body, path or query values") in reasons
    assert all(f.minimization_reason for f in report.failures)
    # I-17: the report's groups describe themselves, saved or not.
    assert report.groups
    for group in report.groups:
        assert group.method and group.path and group.summary and group.first_seen
        assert group.occurrences_in_run == group.occurrences
    if save:
        repo = Repository.open()
        try:
            stored = repo.failures(run_id=report.run.id)
        finally:
            repo.engine.dispose()
        assert [f.minimization_reason for f in stored] == [
            f.minimization_reason for f in report.failures
        ]


# I-29


@pytest.mark.parametrize(
    "auth,uncovered",
    [
        ([], {"Bearer auth": "me", "an API key (header X-API-Key)": "addItem"}),
        (["--auth", "bearer:env:SHOP_SECRET"], {"an API key (header X-API-Key)": "addItem"}),
        (["--auth", "api_key:header:X-API-Key:env:SHOP_SECRET"], {"Bearer auth": "me"}),
        # The right kind of credential under the wrong name covers nothing.
        (["--auth", "api_key:header:X-Other:env:SHOP_SECRET"],
         {"Bearer auth": "me", "an API key (header X-API-Key)": "addItem"}),
    ],
)  # fmt: skip
def test_uncovered_security_is_warned_before_the_run_and_listed(
    shop, workspace, monkeypatch, auth, uncovered
):
    url, calls = shop
    monkeypatch.setenv("SHOP_SECRET", "shop-secret-value")
    result, report = run(workspace, url, "--strategies", "positive", *auth)
    for need, operation in uncovered.items():
        warning = f"Warning: 1 operation requires {need}, which is not configured"
        assert warning in result.stderr
        assert result.stderr.index(warning) < result.stderr.index("[positive]")
        assert any(
            line.startswith(f"{operation} (") and f"requires {need}" in line
            for line in report.limitations
        )
    assert result.stderr.count("which is not configured") == len(uncovered)
    # Still sent, so the refusal itself is checked.
    assert {"/me", "/items"} <= {path for _, path, _ in calls}


def test_security_declared_for_the_whole_document_is_counted(shop, workspace):
    url, _ = shop
    spec = json.loads(json.dumps(SPEC))
    spec["security"] = [{"Token": []}]
    spec["paths"]["/items"]["get"]["security"] = []
    (workspace / "spec.json").write_text(json.dumps(spec))
    result, _ = run(workspace, url, "--strategies", "positive")
    assert "Warning: 2 operations require Bearer auth, which is not configured" in result.stderr


# I-30


def test_the_default_output_is_a_short_summary(shop, workspace):
    url, _ = shop
    result, report = run(workspace, url, "--strategies", "positive,stateful")
    out = result.stdout
    assert len(out.splitlines()) < 25 and "{" not in out
    assert f"Run {report.run.id}: completed" in out
    failed = sum(
        any(check["result"] == "fail" for check in case["checks"])
        for case in json.loads((workspace / "out/run.corpus.json").read_text())["cases"]
    )
    assert f"Cases: {report.run.cases} sent, {failed} with a failed check" in out
    assert (
        f"{report.run.unique_groups} unique failure groups ({report.run.failures} observations)"
        in out
    )
    for category in {failure.category for failure in report.failures}:
        count = sum(failure.category == category for failure in report.failures)
        assert f"  {category}: {count}\n" in out
    assert f"  {(workspace / 'out/run.json').resolve()}\n" in out


def test_the_summary_lists_skipped_operations(shop, workspace):
    url, _ = shop
    (workspace / "sentinel.toml").write_text(
        "seed = 7\n[limits]\nmax_examples_per_op = 2\nrate_limit_rps = 200\n"
        "[target]\nallowed_methods = ['GET']\n"
    )
    result = invoke("test", "spec.json", "--base-url", url, "--strategies", "positive")
    assert result.exit_code == 0, (result.output, result.exception)
    assert "Not tested:\n" in result.stdout
    assert "  Skipped addItem (POST /items): the target does not allow POST.\n" in result.stdout
    assert "Strategy positive could not run on" in result.stdout
    assert "Full report: add --json, or --report-dir DIR\n" in result.stdout


@pytest.mark.parametrize("command", ["test", "perf"])
def test_json_prints_the_whole_report_and_nothing_else(shop, workspace, command):
    url, _ = shop
    extra = ["--strategies", "positive"] if command == "test" else ["--rps", "200"]
    result = invoke(command, "spec.json", "--base-url", url, *extra, "--json")
    assert result.exit_code in (0, 1), (result.output, result.exception)
    body = json.loads(result.stdout)
    assert body["run"]["cases"] > 0 and "coverage" in body
    assert "[positive]" not in result.stderr and "[performance]" not in result.stderr
    plain = invoke(command, "spec.json", "--base-url", url, *extra)
    assert plain.stdout.startswith("Run ") and "Cases: " in plain.stdout
    if command == "perf":
        assert re.search(r"listItems: \d+ requests, median \d+ ms, p95 \d+ ms", plain.stdout)


def test_one_other_format_is_still_printed_and_json_refuses_secrets(shop, workspace):
    url, _ = shop
    arguments = ["test", "spec.json", "--base-url", url, "--strategies", "positive"]
    printed = invoke(*arguments, "--format", "md")
    assert printed.stdout.startswith("# "), (printed.output, printed.exception)
    refused = invoke(*arguments, "--format", "curl", "--include-secrets", "--json")
    assert refused.exit_code == 2 and "cannot be combined" in refused.stderr


def test_the_summary_tells_groups_from_observations():
    report = mock_report.model_copy(deep=True)
    report.run.unique_groups, report.run.failures = 2, 5
    assert "2 unique failure groups (5 observations)\n" in summary(report, [], [], [], None)


# I-31


@pytest.mark.parametrize(
    "url,name",
    [
        ("http://127.0.0.1:8081", "http://127.0.0.1:8081"),
        ("http://127.0.0.1:8082/api/v1/", "http://127.0.0.1:8082/api/v1"),
        ("http://localhost", "http://localhost:80"),
        ("http://[::1]:9000", "http://[::1]:9000"),
    ],
)
def test_cli_targets_are_named_after_the_full_base_url(url, name):
    config = config_for({}, base_url=url)
    assert config.target.name == name
    assert config.target.allow_private_network and config.target.env_kind == "local"
    named = config_for({"target": {"name": "staging copy"}}, base_url=url)
    assert named.target.name == "staging copy"


def test_saved_runs_show_the_target_with_its_port(shop, workspace):
    url, _ = shop
    _, report = run(workspace, url, "--strategies", "positive", "--save")
    assert report.run.target_name == url == report.run.base_url


# I-35


@pytest.mark.parametrize(
    "auth,flags,name",
    [
        ('kind = "headers"\n[auth.values]\nSeed = "env:STEP5_KEY"', [], "Seed"),
        (
            'kind = "headers"\n[auth.values]\nstatus = { ref = "env:STEP5_KEY", secret = false }',
            [],
            "status",
        ),
        (
            (
                'kind = "api_key"\nlocation = "header"\nname = "Method"\n'
                '[auth.values]\nkey = "env:STEP5_KEY"'
            ),
            [],
            "Method",
        ),
        ("", ["--auth", "api_key:header:Total:env:STEP5_KEY"], "Total"),
        (
            (
                'kind = "api_key"\nlocation = "query"\nname = "Seed"\n'
                '[auth.values]\nkey = "env:STEP5_KEY"'
            ),
            [],
            "Seed",
        ),
        (
            (
                'kind = "api_key"\nlocation = "cookie"\nname = "status"\n'
                '[auth.values]\nkey = "env:STEP5_KEY"'
            ),
            [],
            "status",
        ),
        ("", ["--auth", "api_key:query:code:env:STEP5_KEY"], "code"),
        ("", ["--auth", "api_key:cookie:Method:env:STEP5_KEY"], "Method"),
    ],
)
def test_a_reserved_credential_name_is_refused_before_any_request(
    shop, workspace, monkeypatch, auth, flags, name
):
    url, calls = shop
    monkeypatch.setenv("STEP5_KEY", "reserved-name-canary")
    if auth:
        with (workspace / "sentinel.toml").open("a") as settings:
            settings.write(f"[auth]\n{auth}\n")
    result = invoke("test", "spec.json", "--base-url", url, *flags)
    assert result.exit_code == 2, result.output
    assert f" {name} cannot carry a credential" in result.stderr
    assert "canary" not in result.output
    assert calls == []


def test_every_key_a_saved_run_writes_is_reserved(shop, workspace):
    url, _ = shop
    run(workspace, url, "--save", "--strategies", "positive,negative,stateful,performance")
    found = set()

    def collect(value):
        if isinstance(value, dict):
            for key, child in value.items():
                found.add(key)
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    with sqlite3.connect(workspace / "step5.db") as database:
        for table, column in (
            ("event", "payload_json"),
            ("run", "stats_json"),
            ("run", "versions_json"),
            ("run", "env_json"),
        ):
            for (stored,) in database.execute(f"SELECT {column} FROM {table}"):
                collect(json.loads(stored))
    assert {"seed", "coverage", "performance", "schemathesis", "os"} <= found
    assert {key for key in found if key not in RECORD_KEYS and not always_sensitive(key)} == set()


# I-36


@pytest.mark.parametrize(
    "line",
    [
        'X-Key = "env:A=step5-canary"',
        '"X-Key=env:A" = "env:STEP5_KEY"',
        'X-Key = { ref = "env:A=step5-canary", secret = false }',
    ],
)
def test_a_toml_header_reference_with_a_second_equals_sign_is_refused(shop, workspace, line):
    url, calls = shop
    with (workspace / "sentinel.toml").open("a") as settings:
        settings.write(f'[auth]\nkind = "headers"\n[auth.values]\n{line}\n')
    result = invoke("test", "spec.json", "--base-url", url)
    assert result.exit_code == 2, result.output
    assert "Header reference 1 has an extra =" in result.stderr
    assert "canary" not in result.output
    assert calls == []


@pytest.mark.parametrize(
    "toml,flags",
    [
        ("", ["--auth", "api_key:header:X-Key=env:env:STEP5_KEY"]),
        (
            (
                'kind = "api_key"\nlocation = "header"\nname = "X-Key=env"\n'
                '[auth.values]\nkey = "env:STEP5_KEY"'
            ),
            [],
        ),
    ],
)
def test_an_api_key_header_name_with_an_equals_sign_is_refused(
    shop, workspace, monkeypatch, toml, flags
):
    url, calls = shop
    monkeypatch.setenv("STEP5_KEY", "equals-name-canary")
    if toml:
        with (workspace / "sentinel.toml").open("a") as settings:
            settings.write(f"[auth]\n{toml}\n")
    result = invoke("test", "spec.json", "--base-url", url, *flags)
    assert result.exit_code == 2, result.output
    assert "The API key header name has an extra =" in result.stderr
    assert "canary" not in result.output
    assert calls == []
