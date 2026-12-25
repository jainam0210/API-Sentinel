import json

import pytest
from typer.testing import CliRunner

from api_sentinel.analysis.classify import classify
from api_sentinel.analysis.grouping import failure_record
from api_sentinel.cli import main
from api_sentinel.cli.output import read_report
from api_sentinel.reports.reproduction import build
from tests.fixtures.mock_data import config
from tests.unit.store.test_repository import DOC, record

runner = CliRunner()


class FakeEngine:
    def __init__(self, kind="pass"):
        self.kind = kind
        self.configs = []
        self.replayed = []

    def run(self, cfg, sink):
        self.configs.append(cfg)
        case = record(
            sink.run_id,
            f"{sink.run_id}-case",
            response_status=500 if self.kind == "defect" else 200,
            failing=self.kind != "pass",
        )
        check = "not_a_server_error"
        if self.kind == "environment":
            case.response = None
            case.checks[0].name = check = "timeout"
        saved = sink.case(case)
        sink.emit("progress", {"done": 1})
        if self.kind != "pass":
            sink.failure(failure_record(saved, classify(saved, check), check, cfg.seed))

    def replay_cases(self, cfg, cases, document):
        self.replayed.append((cfg, cases, document))
        return [
            item.model_copy(
                update={
                    "response": item.response.model_copy(update={"status": 200}),
                    "checks": [
                        check.model_copy(update={"result": "pass"}) for check in item.checks
                    ],
                }
            )
            for item in cases
        ]


def spec(tmp_path):
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(DOC))
    return path


def test_cli_runs_policies_precedence_reports_and_compare(tmp_path, monkeypatch):
    path = spec(tmp_path)
    monkeypatch.chdir(tmp_path)
    engine = FakeEngine()
    monkeypatch.setattr(main, "engine_adapter", lambda: engine)
    (tmp_path / "sentinel.toml").write_text(
        'seed = 3\nmax_examples = 9\nbase_url = "http://127.0.0.1:7891"\n'
        "[strategies]\npositive = true\nnegative = true\n"
    )
    monkeypatch.setenv("API_SENTINEL_SEED", "5")
    monkeypatch.setenv("API_SENTINEL_MAX_EXAMPLES", "17")
    baseline = tmp_path / "baseline"
    result = runner.invoke(
        main.app, ["test", str(path), "--seed", "42", "--report-dir", str(baseline)]
    )
    assert result.exit_code == 0, (result.output, result.exception)
    summary = read_report(baseline / "run.json")
    assert summary.run.cases == 1
    applied = engine.configs[-1]
    assert applied.seed == 42 and applied.limits.max_examples_per_op == 17
    assert applied.strategies.negative.enabled
    assert applied.engine_versions["schemathesis"]

    engine.kind = "defect"
    current = tmp_path / "current"
    result = runner.invoke(
        main.app,
        [
            "test",
            str(path),
            "--base-url",
            "http://127.0.0.1:7892",
            "--report-dir",
            str(current),
            "--format",
            "json,md,html,junit,sarif,csv,curl,pytest",
            "--fail-on",
            "server-error,regression",
            "--baseline",
            str(baseline / "run.json"),
            "--max-examples",
            "8",
        ],
    )
    assert result.exit_code == 1, (result.output, result.exception)
    assert str(engine.configs[-1].target.base_url).startswith("http://127.0.0.1:7892")
    assert engine.configs[-1].limits.max_examples_per_op == 8
    assert {file.name for file in current.iterdir()} == {
        "run.json",
        "run.corpus.json",
        "run.md",
        "run.html",
        "run.xml",
        "run.sarif",
        "run.csv",
        "run.sh",
        "run.py",
        "regression.json",
    }
    export = json.loads((current / "run.json").read_bytes())
    assert export["comparisons"] == [json.loads((current / "regression.json").read_bytes())]
    assert "Newly failing (1)" in (current / "run.html").read_text()
    assert "Newly failing (1)" in (current / "run.md").read_text()
    comparison = runner.invoke(
        main.app, ["compare", str(baseline / "run.json"), str(current / "run.json"), "--json"]
    )
    assert comparison.exit_code == 0
    assert json.loads(comparison.stdout)["newly_failing"]

    engine.kind = "environment"
    result = runner.invoke(main.app, ["test", str(path)])
    assert result.exit_code == 3, (result.output, result.exception)


def test_cli_save_export_gc_and_replay(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "stored.db"))
    engine = FakeEngine("defect")
    monkeypatch.setattr(main, "engine_adapter", lambda: engine)
    result = runner.invoke(
        main.app,
        [
            "test",
            str(spec(tmp_path)),
            "--base-url",
            "http://127.0.0.1:7893",
            "--save",
            "--report-dir",
            str(tmp_path / "saved-exports"),
            "--json",
            "--fail-on",
            "perf",
        ],
    )
    assert result.exit_code == 0, (result.output, result.exception)
    run_id = json.loads(result.stdout)["run"]["id"]
    from sqlalchemy import select

    from api_sentinel.store.models import Report as StoredReport
    from api_sentinel.store.repo import Repository

    repo = Repository.open()
    try:
        with repo.session() as db:
            export = db.scalars(select(StoredReport).where(StoredReport.run_id == run_id)).one()
            assert export.path == str(tmp_path / "saved-exports" / "run.json")
    finally:
        repo.engine.dispose()
    output = runner.invoke(main.app, ["report", run_id, "--format", "html"])
    assert output.exit_code == 0 and "unique failure groups (1 observations)" in output.stdout
    assert runner.invoke(main.app, ["gc"]).exit_code == 0

    case = record(run_id, "case", response_status=500, failing=True)
    failure = failure_record(case, classify(case, "not_a_server_error"), "not_a_server_error", 42)
    replay = tmp_path / "failure.json"
    item = build(failure, case, None, str(config.target.base_url), config.auth)
    item.specification = DOC
    replay.write_text(item.model_dump_json())
    response = runner.invoke(
        main.app, ["replay", str(replay), "--base-url", "http://127.0.0.1:7894"]
    )
    assert response.exit_code == 0, (response.output, response.exception)
    assert json.loads(response.stdout)["response"]["status"] == 200
    assert str(engine.replayed[0][0].target.base_url).startswith("http://127.0.0.1:7894")
    assert engine.replayed[0][2] == DOC


def test_cli_rejects_missing_authorization_and_can_start_server(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("API_SENTINEL_TOKEN", raising=False)
    engine = FakeEngine()
    monkeypatch.setattr(main, "engine_adapter", lambda: engine)
    remote = ["test", str(spec(tmp_path)), "--base-url", "http://fixture.example.test"]
    assert runner.invoke(main.app, remote).exit_code == 2
    assert engine.configs == []
    assert runner.invoke(main.app, [*remote, "--i-am-authorized"]).exit_code == 0
    assert engine.configs[-1].target.authorized_by
    called = []
    monkeypatch.setattr(main.uvicorn, "run", lambda *args, **kwargs: called.append((args, kwargs)))
    assert runner.invoke(main.app, ["serve", "--host", "0.0.0.0"]).exit_code == 2
    assert called == []
    monkeypatch.setenv("API_SENTINEL_TOKEN", "local-middleware-canary")
    assert runner.invoke(main.app, ["serve", "--host", "0.0.0.0", "--port", "9001"]).exit_code == 0
    assert called[0][1] == {"host": "0.0.0.0", "port": 9001}


def test_cli_perf_forwards_bounded_mode_options(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    engine = FakeEngine()
    monkeypatch.setattr(main, "engine_adapter", lambda: engine)
    monkeypatch.setenv("API_SENTINEL_CONCURRENCY", "999")
    monkeypatch.setenv("API_SENTINEL_RATE_LIMIT_RPS", "invalid")
    monkeypatch.setenv("API_SENTINEL_MAX_RUN_SECONDS", "9999")
    arguments = [
        "perf",
        str(spec(tmp_path)),
        "--base-url",
        "http://127.0.0.1",
        "--duration",
        "8",
        "--rps",
        "9",
    ]
    assert runner.invoke(main.app, arguments + ["--concurrency", "33"]).exit_code == 2
    assert runner.invoke(main.app, arguments + ["--concurrency", "4"]).exit_code == 0
    applied = engine.configs[-1]
    assert applied.strategies.performance.enabled and not applied.strategies.positive.enabled
    assert (
        applied.limits.max_run_seconds,
        applied.limits.concurrency,
        applied.limits.rate_limit_rps,
    ) == (8, 4, 9)


class Samples:
    def __init__(self, elapsed, count=24, performance=False):
        self.elapsed = elapsed
        self.count = count
        self.performance = performance
        self.configs = []

    def run(self, config, sink):
        self.configs.append(config)
        for i in range(self.count):
            case = record(sink.run_id, f"{sink.run_id}-{i}")
            case.elapsed_ms = self.elapsed
            if self.performance:
                case.phase = case.kind = "performance"
            sink.case(case)


def test_cli_regression_options_forward_to_corpus_and_offline_latency(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = spec(tmp_path)
    (tmp_path / "sentinel.toml").write_text(
        'base_url = "http://127.0.0.1"\n[regression]\ncorpus_per_op = 22\n'
        "relative_latency_threshold = 0.8\n"
    )
    engine = Samples(10)
    monkeypatch.setattr(main, "engine_adapter", lambda: engine)
    monkeypatch.setenv("API_SENTINEL_CORPUS_PER_OP", "23")
    monkeypatch.setenv("API_SENTINEL_RELATIVE_LATENCY_THRESHOLD", "0.7")
    base, current = tmp_path / "baseline", tmp_path / "current"
    result = runner.invoke(
        main.app,
        ["test", str(path), "--report-dir", str(base), "--corpus-per-op", "20"],
    )
    assert result.exit_code == 0, result.output
    corpus = json.loads((base / "run.corpus.json").read_bytes())
    assert len(corpus["cases"]) == 20
    applied = engine.configs[-1].strategies.positive.options["regression"]
    assert int(applied["corpus_per_op"]) == 20
    assert float(applied["relative_latency_threshold"]) == 0.7

    engine.elapsed = 14
    command = [
        "test",
        str(path),
        "--report-dir",
        str(current),
        "--baseline",
        str(base / "run.json"),
    ]
    result = runner.invoke(main.app, command)
    assert result.exit_code == 0, result.output
    assert not json.loads((current / "regression.json").read_bytes())["latency_changed"]
    result = runner.invoke(main.app, [*command, "--relative-latency-threshold", "0.2"])
    assert result.exit_code == 1, result.output
    change = json.loads((current / "regression.json").read_bytes())["latency_changed"]
    assert change[0]["fields"]["new_median_ms"] == 14
    compare = runner.invoke(
        main.app, ["compare", str(base / "run.json"), str(current / "run.json"), "--json"]
    )
    assert compare.exit_code == 0
    (offline,) = json.loads(compare.stdout)["latency_changed"]
    assert offline["fields"]["new_median_ms"] == change[0]["fields"]["new_median_ms"]
    assert offline["fields"]["p_value"] < 0.01
    (base / "run.corpus.json").rename(tmp_path / "unavailable.json")
    assert (
        runner.invoke(
            main.app, ["compare", str(base / "run.json"), str(current / "run.json")]
        ).exit_code
        == 2
    )


@pytest.mark.parametrize("save", [False, True])
def test_perf_threshold_failure_export_and_persistence(tmp_path, monkeypatch, save):
    from api_sentinel.store.repo import Repository

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "runs.db"))
    (tmp_path / "sentinel.toml").write_text(
        'base_url = "http://127.0.0.1"\n[strategies.performance.options.p95_ms]\ncatalog = 50\n'
    )
    engine = Samples(85, count=3, performance=True)
    monkeypatch.setattr(main, "engine_adapter", lambda: engine)
    args = ["perf", str(spec(tmp_path)), "--report-dir", str(tmp_path / "exports")]
    result = runner.invoke(main.app, [*args, "--save"] if save else args)
    assert result.exit_code == 1, (result.output, result.exception)
    report = read_report(tmp_path / "exports/run.json")
    (failure,) = report.failures
    assert failure.category == "performance_regression"
    assert failure.minimization == "not_applicable"
    assert (
        "85.00 ms exceeded the 50.00 ms threshold across 3 performance samples"
        in failure.explanation
    )
    assert report.run.failures == report.run.unique_groups == 1
    assert "Controlled measurement" in result.stderr
    if save:
        repo = Repository.open()
        try:
            assert repo.run(report.run.id).failures == 1
            assert repo.failures(run_id=report.run.id) == [failure]
            assert repo.failure_cases(failure.id)[0].phase == "performance"
            assert any(item.type == "failure" for item in repo.events(report.run.id, 0)[0])
            repo.finish_run(report.run.id, "completed")
            assert repo.failures(run_id=report.run.id) == [failure]
        finally:
            repo.engine.dispose()
    engine.elapsed = 50
    result = runner.invoke(main.app, args)
    assert result.exit_code == 0
    assert not read_report(tmp_path / "exports/run.json").failures


@pytest.mark.parametrize(
    ("kind", "code"),
    [("pass", 0), ("defect", 1), ("usage", 2), ("environment", 3), ("internal", 4)],
)
def test_cli_test_exit_codes(tmp_path, monkeypatch, kind, code):
    monkeypatch.chdir(tmp_path)

    class ExitEngine(FakeEngine):
        def run(self, cfg, sink):
            if kind == "internal":
                raise RuntimeError("engine failed with private details")
            super().run(cfg, sink)

    monkeypatch.setattr(main, "engine_adapter", lambda: ExitEngine(kind))
    args = ["test", str(spec(tmp_path)), "--base-url", "http://127.0.0.1"]
    if kind == "usage":
        args += ["--seed", "-1"]
    result = runner.invoke(main.app, args)
    assert result.exit_code == code, (result.output, result.exception)
    if kind == "internal":
        # Step 3M item 2: name the class and the redacted first line, never a traceback.
        assert "Engine execution failed: RuntimeError" in result.output
        assert "Traceback" not in result.output


def test_full_run_canary_covers_sqlite_logs_sse_and_every_export(tmp_path, monkeypatch, caplog):
    from fastapi.testclient import TestClient

    from api_sentinel.contracts.results import Change
    from api_sentinel.server.app import create_app
    from api_sentinel.store.repo import Repository

    canary = "lane-b-complete-run-canary-947"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LANE_B_CREDENTIAL", canary)
    database = tmp_path / "captures.db"
    monkeypatch.setenv("API_SENTINEL_DB", str(database))
    caplog.set_level("INFO", logger="sqlalchemy.engine")

    def poison(case):
        case = case.model_copy(deep=True)
        case.request.body = {"echo": canary}
        case.response.body = {"echo": canary}
        return case

    class CanaryEngine:
        def __init__(self):
            self.failing = False

        def run(self, config, sink):
            raw = poison(record(sink.run_id, f"{sink.run_id}-raw", failing=self.failing))
            raw.checks[0].message = f"Check saw {canary}"
            if self.failing:
                raw.response.status = 500
            saved = sink.case(raw)
            sink.emit("progress", {"message": canary})
            if self.failing:
                finding = classify(saved, "not_a_server_error")
                failure = failure_record(saved, finding, "not_a_server_error", config.seed)
                failure.explanation = f"Failure saw {canary}"
                sink.failure(failure)

    engine = CanaryEngine()
    monkeypatch.setattr(main, "engine_adapter", lambda: engine)
    original_run = main.run_in_process
    original_compare = main.compare_archive

    def run_with_raw_output(adapter, sink):
        report, cases = original_run(adapter, sink)
        if report.failures:
            report.limitations = [f"Fixture limitation {canary}"]
            return report, [poison(case) for case in cases]
        return report, cases

    def compare_with_raw_output(*args):
        comparison = original_compare(*args)
        comparison.behaviour_changed.append(
            Change(operation_id="catalog", case_id="writer", fields={"echo": canary})
        )
        return comparison

    monkeypatch.setattr(main, "run_in_process", run_with_raw_output)
    monkeypatch.setattr(main, "compare_archive", compare_with_raw_output)
    base, current = tmp_path / "baseline", tmp_path / "current"
    args = [
        "test",
        str(spec(tmp_path)),
        "--base-url",
        "http://127.0.0.1",
        "--save",
        "--auth",
        "bearer:env:LANE_B_CREDENTIAL",
    ]
    result = runner.invoke(main.app, [*args, "--report-dir", str(base)])
    assert result.exit_code == 0, (result.output, result.exception)
    repo = Repository.open()
    try:
        with repo.engine.connect():
            # Exercise the worker's repository boundary without a CLI credential scope.
            baseline = read_report(base / "run.json").run
            worker = repo.create_run(baseline.config)
            repo.save_case(poison(record(worker.id, "worker-capture")))
            repo.append_event(worker.id, "progress", {"message": canary})
            repo.finish_run(worker.id, "completed", reason=canary)

            engine.failing = True
            result = runner.invoke(
                main.app,
                [
                    *args,
                    "--report-dir",
                    str(current),
                    "--baseline",
                    str(base / "run.json"),
                    "--format",
                    "json,md,html,junit,sarif,csv,curl,pytest",
                ],
            )
            assert result.exit_code == 1, (result.output, result.exception)
            assert canary not in result.output
            assert {file.name for file in current.iterdir()} == {
                "run.json",
                "run.corpus.json",
                "regression.json",
                "run.md",
                "run.html",
                "run.xml",
                "run.sarif",
                "run.csv",
                "run.sh",
                "run.py",
            }
            for artifact in current.iterdir():
                assert canary.encode() not in artifact.read_bytes(), artifact.name
            assert json.loads((current / "regression.json").read_bytes())["behaviour_changed"][-1][
                "fields"
            ] == {"echo": "[REDACTED]"}
            assert json.loads((current / "run.corpus.json").read_bytes())["cases"][0]["request"][
                "body"
            ] == {"echo": "[REDACTED]"}
            assert b"[REDACTED]" in (tmp_path / "captures.db-wal").read_bytes()
            for artifact in tmp_path.glob("captures.db*"):
                assert canary.encode() not in artifact.read_bytes(), artifact.name

            (failure,) = read_report(current / "run.json").failures
            with TestClient(create_app(repo), base_url="http://127.0.0.1") as client:
                for run_id in (worker.id, failure.run_id):
                    events = client.get(f"/api/v1/runs/{run_id}/events")
                    assert events.status_code == 200 and "[REDACTED]" in events.text
                    assert canary not in events.text
                for fmt in ("json", "curl", "pytest"):
                    exported = client.get(
                        f"/api/v1/failures/{failure.id}/export", params={"format": fmt}
                    )
                    assert exported.status_code == 200 and exported.json()["content"]
                    assert canary not in exported.text
        assert canary.encode() not in database.read_bytes()
        assert canary not in caplog.text
    finally:
        repo.engine.dispose()


def test_include_secrets_resolves_current_env_for_confirmed_curl_stdout_only(tmp_path, monkeypatch):
    import shlex

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "stored.db"))
    monkeypatch.setenv("CURL_FIXTURE_CREDENTIAL", "canary-at-run-time-949")
    monkeypatch.setattr(main, "engine_adapter", lambda: FakeEngine("defect"))
    args = [
        "test",
        str(spec(tmp_path)),
        "--base-url",
        "http://127.0.0.1",
        "--save",
        "--auth",
        "bearer:env:CURL_FIXTURE_CREDENTIAL",
        "--fail-on",
        "perf",
    ]
    saved = runner.invoke(main.app, [*args, "--json"])
    assert saved.exit_code == 0
    run_id = json.loads(saved.stdout)["run"]["id"]

    secret = "canary-at-export-time-95'1"
    monkeypatch.setenv("CURL_FIXTURE_CREDENTIAL", secret)
    command = ["report", run_id, "--format", "curl"]
    default = runner.invoke(main.app, command)
    assert default.exit_code == 0 and "${API_SENTINEL_AUTHORIZATION:?" in default.stdout
    assert runner.invoke(main.app, [*command, "--include-secrets"], input="y\n").exit_code == 2
    assert runner.invoke(main.app, [*command, "--yes-include-secrets"]).exit_code == 2
    explicit = ["--include-secrets", "--yes-include-secrets"]
    refused = runner.invoke(
        main.app, [*args, "--format", "curl", "--report-dir", str(tmp_path / "refused"), *explicit]
    )
    assert refused.exit_code == 2
    assert not (tmp_path / "refused").exists()
    from types import SimpleNamespace

    monkeypatch.setattr(main, "sys", SimpleNamespace(stdin=SimpleNamespace(isatty=lambda: True)))
    declined = runner.invoke(main.app, [*command, "--include-secrets"], input="n\n")
    assert declined.exit_code == 2 and secret not in declined.output
    interactive = runner.invoke(main.app, [*command, "--include-secrets"], input="y\n")
    for result in (
        interactive,
        runner.invoke(main.app, [*command, *explicit]),
        runner.invoke(main.app, [*args, "--format", "curl", *explicit]),
    ):
        assert result.exit_code == 0, (result.output, result.exception)
        assert f"Authorization: Bearer {secret}" in shlex.split(result.stdout, comments=True)
        assert secret not in result.stderr
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"canary-at-run-time-949" not in path.read_bytes(), path.name
            assert secret.encode() not in path.read_bytes(), path.name
            assert (
                shlex.quote(f"Authorization: Bearer {secret}").encode() not in path.read_bytes()
            ), path.name


@pytest.mark.parametrize("where", ["engine", "adapter"])
def test_engine_failure_names_the_exception_without_leaking(tmp_path, monkeypatch, where):
    path = spec(tmp_path)
    monkeypatch.chdir(tmp_path)
    canary = "canary-exception-value-91"
    monkeypatch.setenv("FAIL_TOKEN", canary)

    def explode(*args, **kwargs):
        raise RuntimeError(f"socket state lost for {canary}\nquoted input on a later line")

    if where == "engine":
        monkeypatch.setattr("api_sentinel.engine.transport.Transport.send", explode)
    else:
        monkeypatch.setattr("api_sentinel.cli.execution.SharedEngine.run", explode)
    result = runner.invoke(
        main.app,
        ["test", str(path), "--base-url", "http://127.0.0.1:9", "--auth", "bearer:env:FAIL_TOKEN"],
    )
    assert result.exit_code == 4, (result.output, result.exception)
    assert "Engine execution failed: RuntimeError" in result.output
    assert "socket state lost for [REDACTED]" in result.output
    assert canary not in result.output and "later line" not in result.output
