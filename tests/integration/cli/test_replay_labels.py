"""F-11 labels as the CLI report, the saved run and a supervised worker record them."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from typer.testing import CliRunner

from api_sentinel import worker
from api_sentinel.cli import main
from api_sentinel.cli.execution import Capture, Sink
from api_sentinel.cli.output import read_report
from api_sentinel.contracts.results import CheckResult
from api_sentinel.store.repo import Repository
from tests.fixtures.mock_data import config
from tests.unit.store.test_repository import DOC, record

SPEC = {
    "openapi": "3.0.3",
    "info": {"title": "Labels", "version": "1"},
    "paths": {
        "/items/{item_id}": {
            "get": {
                "operationId": "read",
                "parameters": [
                    {
                        "in": "path",
                        "name": "item_id",
                        "required": True,
                        "schema": {"type": "integer", "minimum": 1, "maximum": 9},
                    }
                ],
                "responses": {"200": {"description": "ok"}},
            }
        }
    },
}


@pytest.fixture
def scripted():
    replies: list[int] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(replies.pop(0) if replies else 200)
            self.send_header("Content-Length", "0")
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}", replies
        server.shutdown()


@pytest.mark.parametrize(
    "statuses,budget,label",
    [
        ([500, 500, 500, 500], 50, "deterministic"),
        ([500, 200, 500, 200], 50, "flaky"),
        ([500, 200, 200, 200], 50, "not_reproduced"),
        ([500], 1, "not_attempted"),
        ([500, 500], 2, "not_attempted"),
        ([500, 500, 500], 3, "not_attempted"),
    ],
)
def test_unshrunk_labels_reach_reports_and_rows(
    scripted, tmp_path, monkeypatch, statuses, budget, label
):
    url, replies = scripted
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "labels.db"))
    (tmp_path / "spec.json").write_text(json.dumps(SPEC))
    (tmp_path / "sentinel.toml").write_text(
        f'base_url = "{url}"\nseed = 7\n[limits]\nmax_requests_total = {budget}\n'
        'max_examples_per_op = 1\nrate_limit_rps = 100\n[checks]\nenabled = ["not_a_server_error"]\n'
    )
    args = ["test", "spec.json", "--strategies", "boundary", "--report-dir", "out", "--save"]
    replies.extend(statuses)
    result = CliRunner().invoke(main.app, args)
    assert result.exit_code == 1, (result.output, result.exception)
    assert not replies, "every scripted reply must be consumed"
    report = read_report(tmp_path / "out" / "run.json")
    assert [f.reproducibility for f in report.failures] == [label]

    repo = Repository.open()
    try:
        assert [f.reproducibility for f in repo.failures(run_id=report.run.id)] == [label]
        queued = repo.create_run(report.run.config)
        repo.mark_running(queued.id)
        replies.extend(statuses)
        assert worker.main(queued.id) == 0
        assert [f.reproducibility for f in repo.failures(run_id=queued.id)] == [label]
    finally:
        repo.engine.dispose()


def test_check_lost_by_shrinking_is_not_attempted():
    """Replays of the smaller case cannot label a check that the smaller case passes."""
    cfg = config.model_copy(update={"spec_version_id": "v"})
    sink = Sink(cfg, DOC, "run")
    bridge = Capture(sink)
    lost = CheckResult(name="response_schema_conformance", result="fail", message="schema")
    original = record("run", "first", response_status=500, failing=True)
    smaller = record("run", "small", response_status=500, failing=True)
    original.checks.append(lost)
    bridge.findings(original, smaller, [smaller] * 3)
    assert {f.check_name: f.reproducibility for f in sink.failures} == {
        "not_a_server_error": "deterministic",
        "response_schema_conformance": "not_attempted",
    }
