import json
import os
import platform
import socket
import subprocess
import sys
from collections import Counter
from pathlib import Path
from time import monotonic, sleep

import httpx
import psutil
import pytest
from fastapi.testclient import TestClient

from api_sentinel.server.app import create_app

SPEC = Path("demo/specs/v1.yaml")


@pytest.fixture
def bookstore(tmp_path, monkeypatch, request):
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "sentinel.db"))
    monkeypatch.setenv("BOOK_KEY", "bookstore-demo-key")
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{listener.getsockname()[1]}"
        with subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "demo.bookstore.app:app",
                "--fd",
                str(listener.fileno()),
                "--log-level",
                "warning",
                "--no-access-log",
            ],
            pass_fds=(listener.fileno(),),
            env={**os.environ, "DEMO_VARIANT": getattr(request, "param", "defective")},
        ) as demo:
            try:
                with httpx.Client(trust_env=False) as client:
                    for _ in range(100):
                        try:
                            if client.get(url + "/health").is_success:
                                break
                        except httpx.ConnectError:
                            pass
                        sleep(0.1)
                    else:
                        pytest.fail("Bookstore did not start")
                yield url
            finally:
                demo.terminate()


def peak_rss(pid):
    """Kernel high-water mark in bytes. Interval sampling of current RSS can miss short peaks."""
    try:
        lines = Path(f"/proc/{pid}/status").read_text().splitlines()
    except (FileNotFoundError, ProcessLookupError):
        return 0
    return next((int(x.split()[1]) * 1024 for x in lines if x.startswith("VmHWM:")), 0)


@pytest.mark.slow
def test_demo_worker_rss(bookstore):
    """Record evidence with this command. Without the variable nothing is written.

    API_SENTINEL_RAW_OUTPUT=/path/to/worker-rss.json \\
        .venv/bin/pytest -q -m slow tests/e2e/test_bookstore_flow.py::test_demo_worker_rss

    API_SENTINEL_RSS_REQUESTS lowers the request limit for the dry run of
    scripts/bench_final.sh. Such a trial is recorded with acceptance false.
    """
    requests = int(os.environ.get("API_SENTINEL_RSS_REQUESTS", "2050"))
    acceptance = requests >= 2050
    app = create_app()
    with TestClient(app, base_url="http://127.0.0.1/api/v1/") as client:
        pid = client.post("projects", json={"name": "Memory"}).json()["id"]
        vid = client.post(
            "specs/import",
            json={
                "project_id": pid,
                "name": "Books",
                "label": "1",
                "source_kind": "file",
                "source": SPEC.read_text(),
            },
        ).json()["id"]
        config = {
            "project_id": pid,
            "spec_version_id": vid,
            "target": {
                "base_url": bookstore,
                "name": "Books",
                "env_kind": "local",
                "authorized_by": "QA",
                "authorized_at": "2025-01-01T00:00:00Z",
                "allowed_methods": ["GET", "POST", "PATCH", "DELETE"],
            },
            "seed": 42,
            # Generation, shrinking, reproduction and sequences dominate worker memory.
            # The final phase fills the remaining request budget.
            "auth": {
                "kind": "api_key",
                "location": "header",
                "name": "X-API-Key",
                "values": {"key": "env:BOOK_KEY"},
            },
            "strategies": {
                name: {"enabled": True}
                for name in (
                    "examples",
                    "positive",
                    "negative",
                    "boundary",
                    "stateful",
                    "performance",
                )
            },
            "limits": {
                "rate_limit_rps": 200,
                "concurrency": 4,
                "max_examples_per_op": 25,
                "max_requests_total": requests,
                "max_run_seconds": 180,
            },
        }
        rid = client.post("runs", json=config).json()["id"]
        proc = psutil.Process(app.state.supervisor.workers[rid].process.pid)
        peak = 0
        start = monotonic()
        while rid in app.state.supervisor.workers:
            try:
                peak = max(peak, peak_rss(proc.pid), proc.memory_info().rss)
            except psutil.NoSuchProcess:
                break
            assert monotonic() - start < 200
            sleep(0.05)
        run = client.get("runs/" + rid).json()
        phases = Counter(case["phase"] for case in client.get(f"runs/{rid}/cases").json())
        evidence = {
            "acceptance": acceptance,
            "cases": run["cases"],
            "status": run["status"],
            "peak_rss_bytes": peak,
            "elapsed_s": monotonic() - start,
            "sample_interval_s": 0.05,
            "seed": 42,
            "variant": "defective",
            "cases_by_phase": dict(phases),
            "peak_source": "VmHWM and psutil RSS",
            "limits": config["limits"],
            "versions": run["config"]["engine_versions"],
            "platform": platform.platform(),
            "python": platform.python_version(),
            "memory": psutil.virtual_memory().total,
            "cpus": psutil.cpu_count(),
        }
        print(json.dumps(evidence))
        assert run["cases"] and run["status"] == "completed"
        if acceptance:
            assert run["cases"] >= 2000
            assert {"positive", "negative", "boundary", "stateful", "performance"} <= phases.keys()
        assert 0 < peak < 600_000_000
        # Publish evidence only for a trial that met every requirement.
        if output := os.environ.get("API_SENTINEL_RAW_OUTPUT"):
            Path(output).write_text(json.dumps(evidence, indent=2) + "\n")


@pytest.mark.e2e
def test_sequence_capture(bookstore, tmp_path):
    from api_sentinel.cli.configuration import config_for
    from api_sentinel.cli.execution import Sink, engine_adapter, run_in_process
    from api_sentinel.spec.validate import load

    config = config_for(
        {
            "target": {"allowed_methods": ["GET", "POST", "DELETE"]},
            "auth": {
                "kind": "api_key",
                "location": "header",
                "name": "X-API-Key",
                "values": {"key": "env:BOOK_KEY"},
            },
            "limits": {"max_examples_per_op": 3, "max_stateful_steps": 4, "rate_limit_rps": 100},
            "selection": {"tags": ["Books"]},
        },
        base_url=bookstore,
        strategies="stateful",
        seed=42,
    )
    sink = Sink(config, load(SPEC))
    report, cases = run_in_process(engine_adapter(), sink)
    assert any(item.links_exercised for item in report.coverage.operations)
    assert any(item.sequence_id and item.step_index == 1 for item in cases)


@pytest.mark.e2e
def test_bookstore_cli(bookstore, tmp_path):
    from xml.etree import ElementTree

    config = tmp_path / "sentinel.toml"
    config.write_text("""[auth]
kind="api_key"
location="header"
name="X-API-Key"
[auth.values]
key="env:BOOK_KEY"
[limits]
rate_limit_rps=80
max_requests_total=160
[target]
# Read-only: the exported failure must replay against data that no write has changed.
allowed_methods=["GET","HEAD","OPTIONS"]
""")
    args = [
        str(Path(sys.executable).with_name("api-sentinel")),
        "test",
        str(SPEC),
        "--config",
        str(config),
        "--base-url",
        bookstore,
        "--strategies",
        "positive,negative,boundary",
        "--seed",
        "42",
        "--max-examples",
        "12",
        "--format",
        "json,junit,curl",
        "--report-dir",
        str(tmp_path),
        "--save",
    ]
    result = subprocess.run(args, capture_output=True, check=False, timeout=70)
    assert result.returncode == 1, result.stderr
    report = json.loads((tmp_path / "run.json").read_text())
    assert report["run"]["status"] == "completed" and report["failures"]
    assert ElementTree.parse(tmp_path / "run.xml").findall(".//failure")
    assert "curl" in (tmp_path / "run.sh").read_text()
    corpus = json.loads((tmp_path / "run.corpus.json").read_text())
    assert {"negative", "positive", "boundary"} <= {c["phase"] for c in corpus["cases"]}
    from signal import SIGINT

    from api_sentinel.store.repo import Repository

    casefile = tmp_path / "failure.json"
    observation = next(
        f
        for f in report["failures"]
        if f["classification"] == "confirmed_contract_violation"
        and f["check_name"] == "response_schema_conformance"
    )
    exported = subprocess.run(
        [
            args[0],
            "report",
            report["run"]["id"],
            "--failure-id",
            observation["id"],
            "--format",
            "json",
        ],
        capture_output=True,
        check=True,
        timeout=20,
    )
    casefile.write_bytes(exported.stdout)
    replay = subprocess.run(
        [args[0], "replay", str(casefile), "--config", str(config)],
        capture_output=True,
        check=False,
        timeout=20,
    )
    assert replay.returncode == 1, replay.stderr
    assert any(
        check["name"] == observation["check_name"] and check["result"] == "fail"
        for check in json.loads(replay.stdout)["checks"]
    )
    repo = Repository.open()
    try:
        with subprocess.Popen(
            args,
            env={**os.environ, "API_SENTINEL_RATE_LIMIT_RPS": "1"},
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as proc:
            for _ in range(200):
                current = repo.runs(None)[0]
                if current.status == "running" and current.cases:
                    break
                sleep(0.05)
            else:
                proc.terminate()
                pytest.fail("No second run progress")
            proc.send_signal(SIGINT)
            assert proc.wait(timeout=10) != 0
            assert repo.run(current.id).status == "cancelled"
            assert repo.cases(current.id)
    finally:
        repo.engine.dispose()


@pytest.mark.parametrize(
    "bookstore,expected", [("correct", 0), ("defective", 1)], indirect=["bookstore"]
)
def test_demo_ci(bookstore, expected, tmp_path):
    from xml.etree import ElementTree

    import yaml

    def load(path):
        return yaml.safe_load(Path(path).read_text())

    workflow = load(".github/workflows/sentinel-demo.yml")
    demo = workflow["jobs"]["demo"]
    matrix = demo["strategy"]["matrix"]["include"]
    assert matrix[expected] == {
        "variant": ("defective" if expected else "correct"),
        "expected": expected,
    }
    inputs = next(s["with"] for s in demo["steps"] if s.get("uses", "").startswith("./.github/"))
    script = load(".github/actions/api-sentinel/action.yml")["runs"]["steps"][0]["run"]
    env = {
        **os.environ,
        "SPEC_PATH": str(SPEC),
        "TARGET_URL": bookstore,
        "CONFIG_PATH": inputs["config"],
        "REPORT_DIR": str(tmp_path),
        "EXPECTED_EXIT": str(expected),
        "STRATEGIES": inputs["strategies"],
        "FAIL_ON": inputs["fail-on"],
    }

    def invoke(code):
        env["EXPECTED_EXIT"] = str(code)
        return subprocess.run(
            ["bash", "-eo", "pipefail", "-c", script],
            env=env,
            check=False,
            capture_output=True,
            timeout=90,
        ).returncode

    assert invoke(expected) == 0
    assert ElementTree.parse(tmp_path / "run.xml").getroot() is not None
    report = json.loads((tmp_path / "run.json").read_bytes())
    results = json.loads((tmp_path / "run.sarif").read_bytes())["runs"][0]["results"]
    assert report["run"]["cases"] > 0 and len(results) == len(report["failures"])
    for result, failed in zip(results, report["failures"], strict=True):
        assert_points_at_operation(result, failed["operation_id"])
    if expected:
        assert results
        assert invoke(0) != 0
        env.update(FAIL_ON="perf", STRATEGIES="positive")
        assert invoke(0) == 0
        config = json.loads((tmp_path / "run.json").read_bytes())["run"]["config"]
        assert {name for name, item in config["strategies"].items() if item["enabled"]} == {
            "positive"
        }


def assert_points_at_operation(result, operation_id):
    """I-39: the file relative to the checkout, at the line that defines the operation."""
    import yaml

    document = yaml.safe_load(SPEC.read_text())
    path, method = next(
        (path, method)
        for path, item in document["paths"].items()
        for method, operation in item.items()
        if isinstance(operation, dict) and operation.get("operationId") == operation_id
    )
    lines = SPEC.read_text().splitlines()
    location = result["locations"][0]["physicalLocation"]
    assert location["artifactLocation"]["uri"] == "demo/specs/v1.yaml"
    line = location["region"]["startLine"]
    assert lines[line - 1].strip() == f"{method}:"
    assert next(text for text in reversed(lines[:line]) if text.startswith("  /")) == f"  {path}:"


def test_sarif_on_stdout_and_from_a_saved_run(bookstore, tmp_path):
    command = str(Path(sys.executable).with_name("api-sentinel"))
    args = [command, "test", str(SPEC), "--config", "examples/bookstore.toml"]
    args += ["--base-url", bookstore, "--strategies", "positive,negative,boundary"]
    args += ["--seed", "42", "--max-examples", "12", "--format", "sarif", "--save"]
    printed = subprocess.run(args, capture_output=True, check=False, timeout=70)
    assert printed.returncode == 1, printed.stderr
    run = json.loads(printed.stdout)["runs"][0]
    assert run["results"]
    for result in run["results"]:
        assert_points_at_operation(result, result["properties"]["operation"])

    args = [command, "report", run["properties"]["runId"], "--format", "sarif"]
    stored = subprocess.run(args, capture_output=True, check=True, timeout=20)
    # A saved run keeps the file's name, not the file, so there is no line to give.
    for result in json.loads(stored.stdout)["runs"][0]["results"]:
        location = result["locations"][0]["physicalLocation"]
        assert location["artifactLocation"]["uri"] == "v1.yaml"
        assert location["region"]["startLine"] == 1


def test_workflow_configuration(tmp_path):
    import yaml

    from api_sentinel.cli.configuration import config_for, read_config

    class UniqueKeys(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            keys = [self.construct_object(key, deep=deep) for key, _ in node.value]
            assert len(keys) == len(set(keys)), "Duplicate YAML keys"
            return super().construct_mapping(node, deep=deep)

    def load(path):
        return yaml.load(Path(path).read_text(), Loader=UniqueKeys)

    steps = load(".github/workflows/ci.yml")["jobs"]["check"]["steps"]
    commands = [s.get("run", "") for s in steps]
    assert commands.index("make check") < commands.index("make e2e")
    assert any("playwright install" in cmd and "chromium" in cmd for cmd in commands)

    jobs = load(".github/workflows/sentinel-demo.yml")["jobs"]
    steps = jobs["demo"]["steps"]
    sarif = next(s for s in steps if "upload-sarif" in s.get("uses", ""))
    assert "github.event.repository.visibility == 'public'" in sarif["if"]
    assert "github.event_name == 'push'" in sarif["if"]
    assert "github.event_name == 'workflow_dispatch'" in sarif["if"]
    assert "hashFiles('reports/run.sarif') != ''" in sarif["if"]
    artifact = next(s for s in steps if "upload-artifact" in s.get("uses", ""))
    assert artifact["with"]["path"] == "reports/" and artifact["if"] == "always()"

    steps = jobs["diff"]["steps"]
    artifact = next(s for s in steps if "upload-artifact" in s.get("uses", ""))
    assert artifact["with"]["path"] == "reports/diff.json"
    diff = next(s["run"] for s in steps if "api-sentinel diff" in s.get("run", ""))
    result = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", diff],
        env={**os.environ, "REPORT_DIR": str(tmp_path)},
        check=False,
        capture_output=True,
        timeout=90,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads((tmp_path / "diff.json").read_bytes())
    assert any(change["severity"] == "breaking" for change in report["changes"])

    action = load(".github/actions/api-sentinel/action.yml")
    example = load("examples/github-actions.yml")["jobs"]["contract"]["steps"]
    inputs = next(s["with"] for s in example if s.get("uses", "").startswith("./.github/"))
    assert set(inputs) <= set(action["inputs"])
    for var, name in {
        "TARGET_URL": "base-url",
        "STRATEGIES": "strategies",
        "FAIL_ON": "fail-on",
    }.items():
        assert f"inputs.{name}" in action["runs"]["steps"][0]["env"][var]
    settings = config_for(read_config(Path("examples/sentinel.toml")), base_url=None)
    assert settings.target.allowed_methods == ["GET", "HEAD", "OPTIONS"]
    assert settings.checks.ignore_volatile == ["$.request_id", "$.updated_at"]


@pytest.mark.parametrize("bookstore", ["correct"], indirect=True)
@pytest.mark.parametrize("body", [None, 'body={title="Probe", author="CLI", price_cents=100}'])
def test_cli_confirmed_lifecycle(bookstore, body, tmp_path):
    """The create request carries a JSON body and type, with or without a configured body."""
    config = tmp_path / "sentinel.toml"
    config.write_text(f"""[auth]
kind="api_key"
location="header"
name="X-API-Key"
[auth.values]
key="env:BOOK_KEY"
[target]
base_url="{bookstore}"
env_kind="local"
allowed_methods=["GET","POST","PATCH","DELETE"]
[limits]
rate_limit_rps=100
[selection]
operation_ids=["createBook","getBook","updateBook","deleteBook"]
[strategies.stateful]
enabled=true
[strategies.stateful.options.crud]
create="createBook"
read="getBook"
update="updateBook"
delete="deleteBook"
changes={{price_cents=1234}}
{body or ""}
""")
    result = subprocess.run(
        [
            str(Path(sys.executable).with_name("api-sentinel")),
            "test",
            str(SPEC),
            "--config",
            str(config),
            "--strategies",
            "stateful",
            "--seed",
            "42",
            "--report-dir",
            str(tmp_path),
        ],
        capture_output=True,
        check=False,
        timeout=70,
    )
    assert result.returncode == 0, result.stderr
    # The final 404 is the point of the lifecycle, not a rejected valid request.
    assert json.loads((tmp_path / "run.json").read_text())["failures"] == []
    cases = json.loads((tmp_path / "run.corpus.json").read_text())["cases"]
    steps = [c for c in cases if c["phase"] == "stateful"]
    assert steps[0]["request"]["content_type"] == "application/json"
    assert [(c["request"]["method"], c["response"]["status"]) for c in steps] == [
        ("POST", 201),
        ("GET", 200),
        ("PATCH", 200),
        ("GET", 200),
        ("DELETE", 204),
        ("GET", 404),
    ]
    books = httpx.get(
        bookstore + "/books", headers={"X-API-Key": "bookstore-demo-key"}, trust_env=False
    )
    assert books.json()["total"] == 6


@pytest.mark.e2e
@pytest.mark.parametrize(
    "strategies,budget",
    [
        ("stateful", 60),
        ("stateful", None),
        ("examples,positive,negative,boundary,stateful", 2000),
    ],
    ids=["stops-inside-sequences", "default-budget", "benchmark-budget"],
)
def test_cli_finishes_within_the_request_budget(bookstore, tmp_path, strategies, budget):
    """A budget stop, also one a library masks inside a sequence, ends the run normally."""
    config = tmp_path / "sentinel.toml"
    config.write_text(f"""[auth]
kind="api_key"
location="header"
name="X-API-Key"
[auth.values]
key="env:BOOK_KEY"
[target]
base_url="{bookstore}"
env_kind="local"
allowed_methods=["GET","POST","PATCH","PUT","DELETE"]
[limits]
rate_limit_rps=200
{f"max_requests_total={budget}" if budget else ""}
""")
    result = subprocess.run(
        [
            str(Path(sys.executable).with_name("api-sentinel")),
            "test",
            str(SPEC),
            "--config",
            str(config),
            "--strategies",
            strategies,
            "--seed",
            "1",
            "--report-dir",
            str(tmp_path),
        ],
        capture_output=True,
        check=False,
        timeout=300,
    )
    assert result.returncode == 1, result.stderr[-800:]  # Findings, not an engine error.
    report = json.loads((tmp_path / "run.json").read_text())
    assert report["run"]["status"] == "completed" and report["failures"]
    limit = report["run"]["config"]["limits"]["max_requests_total"]
    assert report["run"]["cases"] <= limit == (budget or 1000)
    stateful = next(p for p in report["phases"] if p["phase"] == "stateful")
    assert stateful["cleanup"].get("failed", 0) == 0
    if budget == 60:
        assert stateful["stopped"] == "requests"
