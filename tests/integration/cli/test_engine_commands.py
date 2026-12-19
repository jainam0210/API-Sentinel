import json

from typer.testing import CliRunner

from api_sentinel.analysis.classify import classify
from api_sentinel.analysis.grouping import failure_record
from api_sentinel.cli import main
from api_sentinel.contracts.results import Report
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
    summary = Report.model_validate_json((baseline / "run.json").read_bytes())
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
    comparison = runner.invoke(
        main.app, ["compare", str(baseline / "run.json"), str(current / "run.json")]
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
