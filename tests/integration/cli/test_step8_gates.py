"""Step 8 R-09, R-10, R-20, R-21 and D-log-74: a run that could not finish its work says so."""

import json
import re
from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from api_sentinel.cli.output import read_report
from api_sentinel.engine import transport
from api_sentinel.security.fetch import ConnectFailed
from api_sentinel.server.app import create_app
from api_sentinel.store.repo import Repository
from tests.integration.cli.test_step5_cli import invoke, workspace
from tests.integration.engine.scripted import serve
from tests.integration.engine.test_run import Memory

__all__ = ["workspace"]


def op(name):
    return {"operationId": name, "responses": {"200": {"description": "ok"}}}


SPEC = {
    "openapi": "3.0.3",
    "info": {"title": "Gates", "version": "1"},
    "paths": {
        "/a": {"get": op("first")},
        "/b": {"get": op("second"), "delete": op("remove")},
    },
}


@pytest.fixture
def project(workspace):
    (workspace / "spec.json").write_text(json.dumps(SPEC))
    return workspace


def configure(project, *, limits="", rest=""):
    (project / "sentinel.toml").write_text(
        "seed = 7\n[limits]\nrate_limit_rps = 200\nmax_examples_per_op = 3\n"
        f"request_timeout_s = 0.3\n{limits}\n{rest}"
    )


def test_spec(url, *extra):
    return invoke("test", "spec.json", "--base-url", url, *extra)


PERF = ("--strategies", "performance")


test_spec.__test__ = False


def test_a_target_that_exits_mid_run_is_an_environment_failure(project):
    """The fifth request is answered and nothing after it is, as after a crash."""
    configure(project)
    calls = []

    def answer(method, path, body):
        calls.append(path)
        return "exit" if len(calls) == 5 else (200, {})

    with serve(answer) as (url, _):
        result = test_spec(url, "--strategies", "positive,negative,boundary", "--report-dir", "o")
    assert result.exit_code == 3, result.output
    cases = json.loads((project / "o" / "run.corpus.json").read_text())["cases"]
    cases.sort(key=lambda case: case["timestamp"])
    answered = [case for case in cases if case["response"]]
    lost = [case for case in cases if not case["response"]]
    assert len(answered) == 5 and lost
    line = next(line for line in result.output.splitlines() if "stopped answering" in line)
    assert answered[-1]["id"] in line and lost[0]["id"] in line
    assert "Last request sent before the outage: GET /" in line


@pytest.mark.parametrize("baseline", [False, True])
@pytest.mark.parametrize("save", [False, True])
def test_an_operation_that_never_answers_is_an_environment_failure(project, baseline, save):
    configure(project)
    hung = []

    def answer(method, path, body):
        return "hang" if path in hung else (200, {})

    extra = ["--strategies", "positive", *(["--save"] if save else [])]
    with serve(answer) as (url, _):
        healthy = test_spec(url, *extra, "--report-dir", "base")
        assert healthy.exit_code == 0, healthy.output
        if baseline:
            extra += ["--baseline", "base/run.json"]
        hung.append("/a")
        result = test_spec(url, *extra)
        quiet = test_spec(url, *extra, "--json")
    assert result.exit_code == quiet.exit_code == 3, result.output
    assert "No answer from first (GET /a)" in result.output
    assert "second" not in result.output.split("No answer from")[1].splitlines()[0]
    # Machine output stays clean and the reason still reaches the terminal.
    assert json.loads(quiet.stdout) and "No answer from first" in quiet.stderr


def test_an_outage_the_target_recovers_from_is_not_one(project):
    configure(project)
    calls = []

    def answer(method, path, body):
        calls.append(path)
        return None if len(calls) == 2 else (200, {})

    with serve(answer) as (url, _):
        result = test_spec(url, "--strategies", "positive,boundary")
    assert len(calls) > 3 and result.exit_code == 0, result.output


def test_a_request_cut_short_by_the_run_limit_is_not_an_outage(project):
    configure(project, limits="max_run_seconds = 1")
    calls = []

    def answer(method, path, body):
        calls.append(monotonic())
        return "hang" if calls[-1] - calls[0] > 0.85 else (200, {})

    with serve(answer) as (url, _):
        result = test_spec(url, *PERF)
    assert result.exit_code == 0, result.output


THRESHOLD = '[strategies.performance.options.p95_ms]\n"GET /b" = 200\n'


@pytest.mark.parametrize("save", [False, True])
@pytest.mark.parametrize("fail_on", ["perf", "contract"])
def test_a_threshold_without_samples_does_not_pass(project, save, fail_on):
    configure(project, limits="max_requests_total = 1", rest=THRESHOLD)
    extra = ["--fail-on", fail_on, "--report-dir", "o", *(["--save"] if save else [])]
    with serve(lambda *_: (200, {})) as (url, calls):
        result = test_spec(url, *PERF, *extra)
    assert len(calls) == 1
    assert result.exit_code == (3 if fail_on == "perf" else 0), result.output
    assert "threshold not evaluated for GET /b: no usable samples" in result.output
    report = read_report(project / "o" / "run.json")
    assert any("GET /b" in line for line in report.limitations) and not report.failures


@pytest.mark.parametrize("save", [False, True])
def test_a_timeout_is_not_a_latency_regression(project, save):
    configure(
        project,
        limits="max_requests_total = 2",
        rest=THRESHOLD + '[selection]\noperation_ids = ["second"]\n',
    )
    extra = ["--report-dir", "o", *(["--save"] if save else [])]
    with serve(lambda *_: "hang") as (url, _):
        result = test_spec(url, *PERF, *extra)
    assert result.exit_code == 3, result.output
    report = read_report(project / "o" / "run.json")
    assert {f.category for f in report.failures} == {"timeout"}
    (measured,) = report.performance.operations
    assert measured.timeout_rate == 1


def test_a_gate_that_lost_many_samples_is_incomplete_but_a_real_breach_fails(project):
    calls = []

    def answer(method, path, body):
        calls.append(path)
        return "hang" if len(calls) % 3 == 0 else (200, {})

    for limit, code in ((200, 3), (0, 1)):
        calls.clear()
        rest = THRESHOLD.replace("200", str(limit))
        rest += '[selection]\noperation_ids = ["second"]\n'
        configure(project, limits="max_requests_total = 7", rest=rest)
        with serve(answer) as (url, _):
            result = test_spec(url, *PERF)
        assert result.exit_code == code, result.output
        assert ("2 of 7 samples were lost" in result.output) == (code == 3)


READS = '[selection]\noperation_ids = ["first", "second"]\n'


@pytest.mark.parametrize("save", [False, True])
@pytest.mark.parametrize("status", [429, 503])
@pytest.mark.parametrize(
    ("throttled", "said"),
    [
        (("/a",), r"to 1 of 2 operation\(s\): first \(GET /a, \d+ request\(s\)\)\n"),
        (("/a", "/b"), r"to 2 of 2 operation\(s\): first \(GET /a, .*, second \(GET /b, "),
    ],
    ids=["operation", "run"],
)
def test_a_target_that_throttles_every_request_is_incomplete(
    project, throttled, said, status, save
):
    """D-log-74. It holds whatever --fail-on names, and without a Retry-After header."""
    configure(project, rest=READS)
    extra = ["--fail-on", "perf", *(["--save"] if save else [])]
    with serve(lambda _, path, __: (status if path in throttled else 200, {})) as (url, _):
        result = test_spec(url, "--strategies", "positive", *extra)
        quiet = test_spec(url, "--strategies", "positive", *extra, "--json")
    assert result.exit_code == quiet.exit_code == 3, result.output
    line = r"The target throttled every request \(429 or 503\) " + said
    assert re.search(line, result.output), result.output
    assert json.loads(quiet.stdout) and "target throttled every request" in quiet.stderr


@pytest.mark.parametrize("other", [200, 404])
def test_one_other_answer_is_enough_not_to_be_throttled(project, other):
    configure(project, rest=READS)
    calls = []

    def answer(method, path, body):
        calls.append(path)
        return (other if calls.count(path) == 2 else 429), {}

    with serve(answer) as (url, _):
        result = test_spec(url, "--strategies", "positive", "--fail-on", "perf")
    assert result.exit_code == 0 and "throttled" not in result.output, result.output


def test_a_mix_of_throttling_and_silence_is_incomplete_too(project):
    """Neither rule alone covers an operation that answers once with 429 and then hangs."""
    configure(project, rest=READS)
    calls = []

    def answer(method, path, body):
        calls.append(path)
        if path == "/a":
            return (429, {}) if calls.count(path) == 1 else None
        return 200, {}

    with serve(answer) as (url, _):
        result = test_spec(url, "--strategies", "positive")
    assert result.exit_code == 3, result.output
    assert re.search(r"first \(GET /a, \d+ request\(s\), \d+ without a response\)", result.output)


def test_the_stored_report_keeps_an_unevaluated_threshold(project):
    """The dashboard and later exports read it, also after retention removed the samples."""
    configure(project, limits="max_requests_total = 1", rest=THRESHOLD)
    with serve(lambda *_: (200, {})) as (url, _):
        test_spec(url, *PERF, "--save", "--report-dir", "o")
        test_spec(url, *PERF, "--save")
    said = "Performance threshold not evaluated for GET /b: no usable samples"
    assert read_report(project / "o" / "run.json").limitations.count(said) == 1
    run_id = read_report(project / "o" / "run.json").run.id
    repo = Repository.open()
    try:
        with TestClient(create_app(repo), base_url="http://127.0.0.1") as client:
            assert client.put("/api/v1/settings", json={"retention_runs": 1}).is_success
            for _ in range(2):
                report = client.get(f"/api/v1/reports/{run_id}").json()
                assert report["limitations"].count(said) == 1
                assert client.post("/api/v1/settings/gc").is_success
        assert "Retention kept" in repo.report(run_id).limitations[-1]
    finally:
        repo.engine.dispose()
    exported = invoke("report", run_id, "--format", "md")
    assert exported.exit_code == 0 and "threshold not evaluated for GET /b" in exported.output


@pytest.mark.parametrize("save", [False, True])
def test_a_budget_stop_names_the_work_not_done(project, save):
    configure(project, limits="max_requests_total = 1")
    extra = ["--strategies", "positive,boundary", "--report-dir", "o"]
    with serve(lambda *_: (200, {})) as (url, calls):
        result = test_spec(url, *extra, *(["--save"] if save else []))
    assert len(calls) == 1 and result.exit_code == 0, result.output
    (phase,) = read_report(project / "o" / "run.json").phases
    assert (phase.phase, phase.stopped) == ("positive", "requests")
    assert phase.skipped_reason == "operations second; phases boundary, deletes (remove)"
    assert f"Stopped early in positive: requests. Not run: {phase.skipped_reason}" in result.output


def test_a_budget_that_ends_before_the_deletes_says_so(project):
    """Every read is sent. Only the deferred deletes are left out."""
    configure(project, limits="max_requests_total = 2")
    with serve(lambda *_: (200, {})) as (url, calls):
        result = test_spec(url, "--strategies", "positive", "--report-dir", "o")
    assert [method for method, _ in calls] == ["GET", "GET"]
    last = read_report(project / "o" / "run.json").phases[-1]
    assert (last.phase, last.stopped) == ("deletes", "requests")
    assert "Stopped early in deletes: requests" in result.output


@pytest.mark.parametrize("storing", [0, 1.2])
def test_a_waiting_worker_sends_nothing_after_the_first_failed_connection(monkeypatch, storing):
    """Also while the failed case is still being stored and other workers may send."""
    attempts = []

    def refuse(*args, **kwargs):
        attempts.append(monotonic())
        raise ConnectFailed

    monkeypatch.setattr(transport, "exchange", refuse)
    sink = Memory("http://127.0.0.1:9")
    sink.document = lambda _: SPEC
    sink.config.target.allowed_methods = ["GET"]
    for name in ("examples", "positive"):
        getattr(sink.config.strategies, name).enabled = False
    sink.config.strategies.performance.enabled = True
    sink.config.limits.concurrency = 4
    sink.config.limits.rate_limit_rps = 1
    store = sink.case
    monkeypatch.setattr(sink, "case", lambda case: (sleep(storing), store(case)))
    start = monotonic()
    row = sink.execute()
    assert len(attempts) == 1 and monotonic() - start < 0.9 + storing
    assert row.status == "error" and row.cases == 1
    assert sink.events[-1].payload["reason"] == "unreachable"
