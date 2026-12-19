import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from api_sentinel.server.app import create_app

FORMATS = "json,md,html,junit,sarif,csv,curl,pytest"
DOC = {
    "openapi": "3.0.3",
    "info": {"title": "Fixture", "version": "1"},
    "paths": {
        "/item": {
            "get": {
                "operationId": "readItem",
                "description": "Read **one** item",
                "responses": {"200": {"description": "Success"}},
            }
        }
    },
}


@pytest.fixture
def local(tmp_path, monkeypatch):
    secret = "env:CANARY_" + uuid4().hex
    monkeypatch.setenv("TEST_BEARER", secret)
    db = tmp_path / "test.db"
    monkeypatch.setenv("API_SENTINEL_DB", str(db))
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/openapi":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(DOC).encode())
                return
            calls.append(self.headers.get("Authorization"))
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("X-Echo", secret)
            self.end_headers()
            self.wfile.write(json.dumps({"echo": secret}).encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", secret, calls, db
        finally:
            server.shutdown()
            thread.join()


def cli(*args, expected=1):
    result = subprocess.run(
        [str(Path(sys.executable).with_name("api-sentinel")), *args],
        capture_output=True,
        check=False,
        timeout=40,
    )
    assert result.returncode == expected, result.stderr[-600:]
    return result


def test_real_credential_boundaries(local, tmp_path, caplog, monkeypatch):
    url, secret, calls, db = local
    source = tmp_path / "spec.json"
    source.write_text(json.dumps(DOC))
    auth = "bearer:env:TEST_BEARER"
    cfg = tmp_path / "cfg.toml"
    cfg.write_text("[limits]\nrate_limit_rps=100\nmax_requests_total=12\n")
    plugin = tmp_path / "check.py"
    plugin.write_text(
        "from api_sentinel.engine.plugins import check\n@check\ndef response_ok(request,response): return response['status']==200\n"
    )
    args = [
        "test",
        source,
        "--config",
        cfg,
        "--base-url",
        url,
        "--auth",
        auth,
        "--seed",
        "42",
        "--max-examples",
        "1",
        "--plugin",
        plugin,
    ]
    user_file = tmp_path / "cases.yaml"
    user_file.write_text("cases: [{operation: readItem, query: {source: specified}}]")
    args.extend(["--user-yaml", user_file])
    outputs = []
    for name in ("first", "second"):
        folder = tmp_path / name
        extra = ["--baseline", tmp_path / "first/run.json"] if name == "second" else []
        result = cli(*args, "--save", "--report-dir", folder, "--format", FORMATS, *extra)
        outputs.extend([result.stderr, result.stdout])
        assert (folder / "run.corpus.json").exists()
        assert b"specified" in (folder / "run.corpus.json").read_bytes()
        assert b"plugin.response_ok" in (folder / "run.json").read_bytes()
    assert (folder / "regression.json").exists()
    included = cli(*args, "--format", "curl", "--include-secrets", "--yes-include-secrets")
    assert secret.encode() in included.stdout
    outputs.append(included.stderr)
    # Observe both worker streams in this test while launching the normal executable.
    popen = subprocess.Popen
    children = []

    def observe(args, **kwargs):
        if "api_sentinel.worker" in args:
            with (tmp_path / "worker.log").open("wb") as log:
                child = popen(args, **{**kwargs, "stdout": log, "stderr": log})
                children.append(child)
                return child
        return popen(args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", observe)
    with TestClient(create_app(), base_url="http://127.0.0.1/api/v1/") as client:
        pid = client.post("projects", json={"name": "Canary"}).json()["id"]
        vid = client.post(
            "specs/import",
            json={
                "name": "Fixture",
                "label": "1",
                "project_id": pid,
                "source_kind": "paste",
                "source": source.read_text(),
            },
        ).json()["id"]
        assert client.get("settings").json()["data_dir"] == str(tmp_path)
        assert client.post("settings/gc").json() == {"cases_removed": 0}
        token = client.post("sessions", json={"value": secret}).json()["reference"]
        assert token.startswith("session:")
        config = {
            "project_id": pid,
            "spec_version_id": vid,
            "seed": 42,
            "limits": {"max_examples_per_op": 1, "max_requests_total": 12, "rate_limit_rps": 100},
            "target": {
                "name": "local",
                "base_url": url,
                "env_kind": "local",
                "authorized_by": "tests",
                "authorized_at": "2025-01-01T00:00:00Z",
            },
            "auth": {"kind": "bearer", "values": {"token": token}},
        }
        created = client.post("runs", json=config)
        assert created.is_success, created.text
        run = "runs/" + created.json()["id"]
        events = client.get(run + "/events")
        outputs.append(events.content)
        assert "event: run_done" in events.text, events.text[-500:]
        resumed = client.get(run + "/events", headers={"Last-Event-ID": "1"})
        assert resumed.text == events.text.split("\n\n", 1)[1]
        outputs.append(resumed.content)
        assert client.get(run).json()["status"] == "completed"
        rid = created.json()["id"]
        for fmt in FORMATS.split(","):
            response = client.get(f"reports/{rid}/export?format={fmt}")
            assert response.is_success
            outputs.append(response.content)
        failure = client.get(run + "/failures").json()[0]
        path = "failures/" + failure["id"]
        for fmt in ("curl", "json", "pytest"):
            response = client.get(path + "/export?format=" + fmt)
            assert response.is_success
            outputs.append(response.content)
            if fmt == "json":
                replay = tmp_path / "failure.json"
                replay.write_text(response.json()["content"])
        result = cli("replay", replay, "--auth", auth)
        outputs.extend([result.stdout, result.stderr])
        response = client.post(path + "/replay")
        assert response.is_success and response.json()["response"]["status"] == 500
        outputs.append(response.content)
        assert len(children) == 1 and children[0].wait(timeout=10) == 0
        assert calls and set(calls) == {"Bearer " + secret}
        assert Path(str(db) + "-wal").stat().st_size
        outputs.append(caplog.text.encode())
        outputs.extend(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
        for i, output in enumerate(outputs):
            assert secret.encode() not in output, i


def test_measured_threshold(local, tmp_path):
    url, _, calls, _ = local
    source = tmp_path / "spec.json"
    source.write_text(json.dumps(DOC))
    cfg = tmp_path / "perf.toml"
    cfg.write_text(
        "[limits]\nmax_requests_total=4\n[strategies.performance.options.p95_ms]\nreadItem=0.00001\n"
    )
    result = cli("perf", source, "--config", cfg, "--base-url", url, "--duration", "5", "--save")
    assert len(calls) == 4
    assert b"performance_regression" in result.stdout


def test_live_import_admission_and_killed_worker_recovery(local, monkeypatch):
    from time import sleep

    from api_sentinel.cli.configuration import config_for
    from api_sentinel.server.runs import spawn_worker
    from api_sentinel.store.repo import Repository

    url, _, _, _ = local
    repo = Repository.open()
    project = repo.create_project("Recovery")
    with TestClient(create_app(repo), base_url="http://127.0.0.1/api/v1/") as client:
        body = {
            "project_id": project.id,
            "name": "QA",
            "label": "one",
            "source_kind": "url",
            "source": url + "/openapi",
        }
        assert client.post("specs/import", json=body).status_code == 422
        monkeypatch.setenv("API_SENTINEL_LOCAL_SPEC_ORIGIN", url)
        response = client.post("specs/import", json=body)
        assert response.is_success, response.text
        version = response.json()
        ops = client.get(f"specs/{version['spec_id']}/versions/{version['id']}/operations").json()
        assert ops[0]["description"] == "Read **one** item"
        config = config_for(
            {
                "project_id": project.id,
                "spec_version_id": version["id"],
                "limits": {"max_requests_total": 100, "rate_limit_rps": 2},
            },
            base_url=url,
            strategies="performance",
            seed=42,
        )
        first = client.post("runs", json=config.model_dump(mode="json")).json()
        other = client.post("runs", json=config.model_dump(mode="json")).json()
        assert first["status"] == "running" and other["status"] == "queued"
        assert client.post(f"runs/{other['id']}/cancel").json()["status"] == "cancelled"
        client.post(f"runs/{first['id']}/cancel")
    rid = repo.create_run(config).id
    repo.mark_running(rid)
    proc = spawn_worker(repo, rid)
    try:
        for _ in range(250):
            if repo.cases(rid):
                break
            sleep(0.05)
        assert repo.cases(rid)
    finally:
        proc.kill()
        proc.wait(timeout=10)
    assert repo.run(rid).status == "running"
    with TestClient(create_app(repo), base_url="http://127.0.0.1/api/v1/") as client:
        assert client.get(f"runs/{rid}").json()["status"] == "interrupted"
        assert client.get(f"runs/{rid}/cases").json()
    repo.engine.dispose()
