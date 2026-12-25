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
    from threading import Lock
    from time import sleep

    class Calls(list):
        measure = False
        active = peak = 0
        lock = Lock()

    calls = Calls()
    calls.issued = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if self.path != "/oauth":
                self.send_error(404)
                return
            calls.issued.append("env:" + uuid4().hex)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps({"access_token": calls.issued[-1], "expires_in": 300}).encode()
            )

        def do_GET(self):
            if self.path == "/openapi":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(DOC).encode())
                return
            calls.append(self.headers.get("Authorization"))
            if calls.issued:
                self.send_response(401 if len(calls.issued) == 1 else 500)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"echo": self.headers.get("Authorization")}).encode())
                return
            if calls.measure:
                with calls.lock:
                    calls.active += 1
                    calls.peak = max(calls.active, calls.peak)
                sleep(0.1)
                with calls.lock:
                    calls.active -= 1
                self.send_response(200)
                self.end_headers()
                return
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
    # Challenge each boundary *after* upstream masking. Also scan the handoff
    # to the ORM, before the independent JSON bind processor can mask a fault.
    from api_sentinel.cli.output import load_archive, write_reports
    from api_sentinel.store.repo import Repository

    report, corpus = load_archive(folder / "run.json")
    probe = corpus[0].model_copy(deep=True)
    probe.request.query["boundary_echo"] = secret
    write_reports(tmp_path / "probe", report, [probe], ["json"], [])
    archive = (tmp_path / "probe/run.corpus.json").read_bytes()
    assert b"boundary_echo" in archive
    outputs.append(archive)
    repo = Repository.open()
    try:
        probe.run_id = repo.create_run(report.run.config).id
        probe.id = uuid4().hex
        repo.mark_running(probe.run_id)
        saved = repo.save_case(probe)
        assert "boundary_echo" in saved.request.query
        outputs.append(saved.model_dump_json().encode())
        repo.finish_run(probe.run_id, "completed")
    finally:
        repo.engine.dispose()
    included = cli(*args, "--format", "curl", "--include-secrets", "--yes-include-secrets")
    assert secret.encode() in included.stdout
    outputs.append(included.stderr)
    # Observe both worker streams in this test while launching the normal executable.
    popen = subprocess.Popen
    children = []

    def observe(args, **kwargs):
        if "api_sentinel.worker" in args:
            with (tmp_path / "worker.log").open("ab") as log:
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
        assert client.post("settings/gc").json()["cases_removed"] == 0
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
        from api_sentinel.contracts.results import Event

        frames = [
            Event.model_validate_json(line[6:])
            for line in events.text.splitlines()
            if line.startswith("data: ")
        ]
        assert [item.seq for item in frames] == list(range(1, len(frames) + 1))
        assert frames[0].type == "run_started" and frames[-1].type == "run_done"
        assert any(f.type == "failure" and f.payload["failure_id"] for f in frames)
        assert any(
            f.type == "case_done" and f.payload["operation_id"] == "readItem" for f in frames
        )
        progress = [f.payload for f in frames if f.type == "progress"]
        assert progress and progress[-1]["cases"] > 0 and progress[-1]["failures"] > 0
        for field, value in (
            ("cases", -1),
            ("phase", 1),
            ("elapsed_seconds", False),
            ("allow_unsafe_production", 1),
        ):
            with pytest.raises(ValueError):
                Event.model_validate({**frames[0].model_dump(), "payload": {field: value}})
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
        calls.clear()
        monkeypatch.setenv("LOCAL_CLIENT_ID", uuid4().hex)
        monkeypatch.setenv("LOCAL_CLIENT_SECRET", secret)
        config["auth"] = {
            "kind": "oauth2_cc",
            "token_url": url + "/oauth",
            "values": {
                "client_id": "env:LOCAL_CLIENT_ID",
                "client_secret": "env:LOCAL_CLIENT_SECRET",
            },
        }
        config["target"]["extra_allowed_hosts"] = ["127.0.0.1"]
        oauth = client.post("runs", json=config)
        assert oauth.is_success
        oid = oauth.json()["id"]
        stream = client.get(f"runs/{oid}/events")
        outputs.append(stream.content)
        assert "event: run_done" in stream.text
        assert len(calls.issued) == 2 and len(calls) >= 2
        assert all(c == "Bearer " + t for c, t in zip(calls[:2], calls.issued, strict=True))
        assert len(children) == 2 and children[1].wait(timeout=10) == 0
        for fmt in FORMATS.split(","):
            exported = client.get(f"reports/{oid}/export?format={fmt}")
            assert exported.is_success
            outputs.append(exported.content)
        for fmt in ("curl", "json", "pytest"):
            fid = client.get(f"runs/{oid}/failures").json()[0]["id"]
            exported = client.get(f"failures/{fid}/export?format={fmt}")
            assert exported.is_success
            outputs.append(exported.content)
        assert Path(str(db) + "-wal").stat().st_size
        outputs.append(caplog.text.encode())
        outputs.extend(p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
        for i, output in enumerate(outputs):
            if any(value.encode() in output for value in [secret, *calls.issued]):
                pytest.fail(f"Credential disclosure in scanned output {i}", pytrace=False)


@pytest.mark.parametrize("key", ["GET /item", "readItem", "GET /unknown"])
def test_measured_threshold(local, tmp_path, key):
    from api_sentinel.cli.output import load_archive
    from api_sentinel.store.repo import Repository

    url, _, calls, _ = local
    source = tmp_path / "spec.json"
    source.write_text(json.dumps(DOC))
    cfg = tmp_path / "perf.toml"
    cfg.write_text(
        f'[limits]\nmax_requests_total=4\n[strategies.performance.options.p95_ms]\n"{key}"=0.00001\n'
    )
    calls.measure = True
    invalid = key.endswith("unknown")
    cli(
        "perf",
        source,
        "--config",
        cfg,
        "--base-url",
        url,
        "--duration",
        "5",
        "--concurrency",
        "2",
        "--save",
        "--report-dir",
        tmp_path,
        expected=2 if invalid else 1,
    )
    if invalid:
        assert not calls
        return
    assert len(calls) == 4
    report, _ = load_archive(tmp_path / "run.json")
    assert calls.peak == 2 and report.performance.operations[0].requests_per_second > 0
    (failure,) = [f for f in report.failures if f.category == "performance_regression"]
    repo = Repository.open()
    assert repo.failure(failure.id).operation_id == "readItem"
    repo.engine.dispose()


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
        sid = version["spec_id"]
        refreshed = client.post(f"specs/{sid}/refresh")
        assert refreshed.is_success and refreshed.json()["id"] != version["id"]
        assert client.delete(f"specs/{sid}/versions/{refreshed.json()['id']}").is_success
        extra = client.post("projects", json={"name": "Disposable"}).json()["id"]
        assert client.patch(f"projects/{extra}", json={"name": "Updated"}).is_success
        assert client.get(f"projects/{extra}").json()["name"] == "Updated"
        assert client.delete(f"projects/{extra}").is_success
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
        data = config.model_dump(mode="json")
        target = {**data["target"], "project_id": project.id}
        tid = client.post("targets", json=target).json()["id"]
        assert client.put(f"targets/{tid}", json={**target, "name": "Updated"}).is_success
        assert client.get(f"targets/{tid}").json()["name"] == "Updated"
        assert client.delete(f"targets/{tid}").is_success
        saved = client.post("configs", json={"name": "Saved", "config": data}).json()
        assert saved in client.get("configs", params={"project_id": project.id}).json()
        assert client.delete(f"configs/{saved['id']}").is_success
        first = client.post("runs", json=data).json()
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


@pytest.mark.parametrize("expires", [True, False])
def test_two_target_replay(tmp_path, monkeypatch, expires):
    from threading import Lock
    from time import sleep

    from api_sentinel.cli.configuration import config_for
    from api_sentinel.store.repo import Repository
    from tests.unit.store.test_repository import configured, record

    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "replay.db"))
    repo = Repository.open()
    project, version, _ = configured(repo)
    servers = []
    runs = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            index = int(self.path.split("?")[0].split("/")[-1])
            with self.server.lock:
                self.server.calls.append(index)
                self.server.active += 1
                self.server.peak = max(self.server.peak, self.server.active)
            sleep(0.12 if index % 2 == 0 else 0.04)
            with self.server.lock:
                self.server.active -= 1
            self.send_response(500 if self.server.changed and index == 1 else 200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"index": index}).encode())

    try:
        for changed in (False, True):
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            servers.append(server)
            server.lock = Lock()
            server.calls = []
            server.changed = changed
            server.active = server.peak = 0
            Thread(target=server.serve_forever, daemon=True).start()
            cfg = config_for(
                {
                    "project_id": project.id,
                    "spec_version_id": version.id,
                    "limits": {
                        "concurrency": 2,
                        "rate_limit_rps": 1 if expires else 150,
                        "max_requests_total": 6,
                        "max_run_seconds": 1 if expires else 20,
                    },
                },
                base_url=f"http://127.0.0.1:{server.server_port}",
                strategies="positive",
                seed=42,
            )
            rid = repo.create_run(cfg).id
            runs.append(rid)
            repo.mark_running(rid)
            for i in range(6):
                case = record(rid, f"{rid}-{i}")
                case.request.path = {"id": i}
                repo.save_case(case)
            repo.finish_run(rid, "completed")
        with TestClient(create_app(repo), base_url="http://127.0.0.1") as client:
            response = client.post(
                "/api/v1/compare",
                json={
                    "project_id": project.id,
                    "run_a": runs[0],
                    "run_b": runs[1],
                    "kind": "replay",
                },
            )
            assert response.is_success
            result = response.json()
            assert client.get(f"/api/v1/compare/{result['id']}").json() == result
            if expires:
                assert result["replay_omitted"] == 6 and not result["status_changed"]
                assert len(servers[0].calls) <= 1 and not servers[1].calls
                return
            assert result["replay_omitted"] == 3
            assert [c["case_id"] for c in result["status_changed"]] == [runs[0] + "-1"]
            assert sorted(servers[0].calls) == [0, 0, 1, 1, 2, 2]
            assert sorted(servers[1].calls) == [0, 1, 2]
            assert all(s.peak == 2 for s in servers)
            for server in servers:
                server.calls.clear()
            stored = json.loads(cli("compare", *runs, "--stored", "--json", expected=0).stdout)
            assert stored["kind"] == "compare" and not stored["status_changed"]
            assert all(not server.calls for server in servers)
            args = ("compare", *runs, "--stored", "--replay", "--json")
            replayed = json.loads(cli(*args, expected=0).stdout)
            assert replayed.keys() == result.keys()
            assert replayed["kind"] == "replay" and replayed["replay_omitted"] == 3
            # The same findings; each replay measures its own latency.
            findings = [
                [
                    {k: v for k, v in item.items() if k not in ("baseline", "current")}
                    for item in run
                ]
                for run in (replayed["status_changed"], result["status_changed"])
            ]
            assert findings[0] == findings[1]
            for side in ("baseline", "current"):
                assert [c[side]["status"] for c in replayed["status_changed"]] == [
                    c[side]["status"] for c in result["status_changed"]
                ]
            assert sorted(servers[0].calls) == [0, 0, 1, 1, 2, 2]
            assert sorted(servers[1].calls) == [0, 1, 2]
            assert client.get(f"/api/v1/compare/{replayed['id']}").json() == replayed
            cli("compare", *runs, "--replay", expected=2)
            cli("compare", runs[0], "missing", "--stored", expected=2)
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
        repo.engine.dispose()


def test_installed_gc_preserves_failure_corpus_and_summaries(tmp_path, monkeypatch):
    from api_sentinel.analysis.classify import classify
    from api_sentinel.analysis.grouping import failure_record
    from api_sentinel.contracts.api import Settings
    from api_sentinel.store.repo import Repository
    from tests.unit.store.test_repository import configured, record

    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "gc.db"))
    repo = Repository.open()
    try:
        repo.settings(Settings(retention_runs=1))
        _, _, config = configured(repo)
        old = repo.create_run(config).id
        repo.mark_running(old)
        for index in range(30):
            repo.save_case(record(old, f"old-{index}"))
        failed = repo.save_case(record(old, "failure", response_status=500, failing=True))
        check = "not_a_server_error"
        finding = repo.save_failure(failure_record(failed, classify(failed, check), check, 42))
        repo.finish_run(old, "completed")

        recent = repo.create_run(config).id
        repo.mark_running(recent)
        repo.save_case(record(recent, "recent"))
        repo.finish_run(recent, "completed")
        before = json.loads(cli("report", old, "--format", "json", expected=0).stdout)
        assert cli("gc", expected=0).stdout.splitlines()[-1] == b"Removed 5 case records"
        assert cli("gc", expected=0).stdout.splitlines()[-1] == b"Removed 0 case records"
        after = json.loads(cli("report", old, "--format", "json", expected=0).stdout)
        for key in ("run", "coverage", "performance", "failures", "groups"):
            assert after[key] == before[key]
        assert after["run"]["cases"] == 31
        assert any("Retention kept" in item for item in after["limitations"])
        retained = repo.cases(old)
        assert len(retained) == 26 and failed.id in {case.id for case in retained}
        assert repo.failure_cases(finding.id)[0].id == failed.id
        assert [case.id for case in repo.cases(recent)] == ["recent"]
    finally:
        repo.engine.dispose()


@pytest.mark.skipif(sys.platform != "linux", reason="POSIX worker signal escalation")
def test_stopped_worker_escalation(local):
    import os
    import signal

    from api_sentinel.cli.configuration import config_for
    from api_sentinel.server.runs import Supervisor
    from api_sentinel.store.repo import Repository
    from tests.unit.store.test_repository import configured

    url, _, _, _ = local
    repo = Repository.open()
    project, version, _ = configured(repo)
    cfg = config_for(
        {"project_id": project.id, "spec_version_id": version.id},
        base_url=url,
        strategies="positive",
        seed=42,
    )
    supervisor = Supervisor(repo, cancel_grace=0.1, terminate_grace=0.1, poll_interval=0.01)
    run = supervisor.submit(cfg)
    worker = supervisor.workers[run.id]
    try:
        os.kill(worker.process.pid, signal.SIGSTOP)
        supervisor.cancel(run.id)
        worker.thread.join(timeout=4)
        assert worker.process.poll() == -signal.SIGKILL
        assert repo.run(run.id).status == "cancelled"
    finally:
        if worker.process.poll() is None:
            worker.process.kill()
        supervisor.close()
        repo.engine.dispose()
