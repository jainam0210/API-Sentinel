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

    API_SENTINEL_RAW_OUTPUT=bench/results/raw/step3a-worker-rss.json \\
        .venv/bin/pytest -q -m slow tests/e2e/test_bookstore_flow.py::test_demo_worker_rss
    """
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
                "max_requests_total": 2050,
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
        assert run["cases"] >= 2000 and run["status"] == "completed"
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
    matrix = workflow["jobs"]["demo"]["strategy"]["matrix"]["include"]
    assert matrix[expected]["expected"] == expected
    steps = workflow["jobs"]["demo"]["steps"]
    assert any("upload-sarif" in s.get("uses", "") for s in steps)
    assert any("upload-artifact" in s.get("uses", "") for s in steps)
    assert load("examples/github-actions.yml")["jobs"]
    script = load(".github/actions/api-sentinel/action.yml")["runs"]["steps"][0]["run"]
    env = {
        **os.environ,
        "SPEC_PATH": str(SPEC),
        "TARGET_URL": bookstore,
        "CONFIG_PATH": "examples/bookstore.toml",
        "REPORT_DIR": str(tmp_path),
        "EXPECTED_EXIT": str(expected),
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
    if expected:
        assert results
        assert invoke(0) != 0
    else:
        diff = next(s["run"] for s in steps if "api-sentinel diff" in s.get("run", ""))
        assert (
            subprocess.run(
                ["bash", "-eo", "pipefail", "-c", diff], env=env, check=False, capture_output=True
            ).returncode
            == 0
        )
