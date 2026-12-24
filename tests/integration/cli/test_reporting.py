"""Step 3M items 6 and 8: phase throughput and passed counts in saved and file reports."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from typer.testing import CliRunner

from api_sentinel.cli import main
from api_sentinel.cli.output import read_report
from api_sentinel.store import retention
from api_sentinel.store.repo import Repository
from tests.integration.cli.test_replay_labels import SPEC


@pytest.fixture
def healthy():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}"
        server.shutdown()


def run(tmp_path, url, name, strategies, *extra):
    result = CliRunner().invoke(
        main.app,
        ["test", "spec.json", "--base-url", url, "--strategies", strategies]
        + ["--report-dir", name, *extra],
    )
    assert result.exit_code == 0, (result.output, result.exception)
    return read_report(tmp_path / name / "run.json")


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "reports.db"))
    (tmp_path / "spec.json").write_text(json.dumps(SPEC))
    (tmp_path / "sentinel.toml").write_text(
        "[limits]\nmax_requests_total = 40\nmax_examples_per_op = 4\nrate_limit_rps = 40\n"
    )
    return tmp_path


@pytest.mark.parametrize("save", [False, True])
def test_throughput_uses_the_performance_phase_only(healthy, workspace, save):
    flags = ["--save"] if save else []
    report = run(workspace, healthy, "mixed", "positive,performance", *flags)
    (phase,) = [p for p in report.phases if p.phase == "performance"]
    (operation,) = report.performance.operations
    assert phase.label == "controlled measurement, not a load test"
    assert 0 < phase.requests < operation.n, "latency still covers every case"
    expected = phase.requests / phase.duration_seconds
    assert operation.requests_per_second == pytest.approx(expected)
    assert report.run.passed == report.run.cases == 40
    if save:
        repo = Repository.open()
        try:
            stored = repo.report(report.run.id)
            assert stored.performance == report.performance and stored.phases == report.phases
            assert repo.performance(report.run.id) == report.performance
        finally:
            repo.engine.dispose()

    without = run(workspace, healthy, "plain", "positive", *flags)
    assert [o.requests_per_second for o in without.performance.operations] == [None]


def test_passed_count_survives_gc(healthy, workspace):
    old = run(workspace, healthy, "old", "performance", "--save")
    run(workspace, healthy, "new", "positive", "--save")
    repo = Repository.open()
    try:
        assert retention.collect(repo, keep=1).cases_removed > 0
        events, _ = repo.events(old.run.id, 0)
        assert not [e for e in events if e.type in ("case_done", "progress")]
        kept = repo.run(old.run.id)
        assert (kept.passed, kept.cases) == (40, 40)
        assert repo.report(old.run.id).phases == old.phases
    finally:
        repo.engine.dispose()
