"""A configured credential under eight characters is refused before anything is sent (D-log-54)."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from api_sentinel.cli import main
from api_sentinel.cli.output import read_report
from api_sentinel.server.app import create_app
from api_sentinel.store.repo import Repository
from tests.integration.server.test_live_api import configured

SHORT = "q7-Zk2x"  # Seven characters.
LONG = SHORT + "w"
REFUSED = "Credential 'token' from env:TARGET_TOKEN is shorter than 8 characters"
DOC = {
    "openapi": "3.0.3",
    "info": {"title": "Length", "version": "1"},
    "paths": {"/x": {"get": {"operationId": "read", "responses": {"200": {"description": "ok"}}}}},
}


@pytest.fixture
def target(tmp_path, monkeypatch):
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            hits.append(self.path)
            self.send_response(500)  # A failure, so there is something to replay.
            self.send_header("Content-Length", "0")
            self.end_headers()

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "length.db"))
    (tmp_path / "spec.json").write_text(json.dumps(DOC))
    (tmp_path / "config.toml").write_text("[limits]\nrate_limit_rps = 100\n")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}", hits, tmp_path
        server.shutdown()
        thread.join()


def cli(*args, expected):
    result = CliRunner().invoke(main.app, list(args))
    assert result.exit_code == expected, (result.output, result.exception)
    return result


def refused(result):
    assert result.stderr == REFUSED + "\n"
    assert SHORT not in result.output


def test_every_cli_and_api_path_refuses_a_short_value(target, monkeypatch):
    url, hits, root = target
    run = ["test", "spec.json", "--config", "config.toml", "--base-url", url]
    run += ["--auth", "bearer:env:TARGET_TOKEN", "--strategies", "positive", "--save"]

    monkeypatch.setenv("TARGET_TOKEN", SHORT)
    refused(cli(*run, expected=2))
    assert hits == []
    empty = Repository.open()
    try:
        assert empty.runs(None) == []  # Refused as configuration, before a run exists.
    finally:
        empty.engine.dispose()

    # Eight characters are enough. Two stored runs give the later commands their input.
    monkeypatch.setenv("TARGET_TOKEN", LONG)
    reports = []
    for name in ("first", "second"):
        cli(*run, "--report-dir", name, expected=1)
        reports.append(read_report(root / name / "run.json"))
    old, new = (report.run.id for report in reports)
    failure = reports[0].failures[0].id
    exported = cli("report", old, "--failure-id", failure, "--format", "json", expected=0).stdout
    (root / "failure.json").write_text(exported)

    monkeypatch.setenv("TARGET_TOKEN", SHORT)
    sent = len(hits)
    replay = ["replay", "failure.json", "--auth", "bearer:env:TARGET_TOKEN"]
    refused(cli(*replay, expected=2))
    refused(cli("compare", old, new, "--stored", "--replay", expected=2))

    repo = Repository.open()
    try:
        config = repo.run(old).config.model_dump(mode="json", by_alias=True)
        named = {"name": "length", "config": config}
        compare = {"project_id": config["project_id"], "run_a": old, "run_b": new, "kind": "replay"}
        runs, saved = len(repo.runs(None)), len(repo.configs(None))
        with TestClient(create_app(repo), base_url="http://127.0.0.1/api/v1/") as client:
            for path, body in [
                ("runs", config),
                ("configs", named),
                (f"failures/{failure}/replay", None),
                ("compare", compare),
            ]:
                response = client.post(path, json=body)
                assert response.status_code == 422, (path, response.text)
                assert response.json() == {"detail": REFUSED}, path
            assert (len(repo.runs(None)), len(repo.configs(None))) == (runs, saved)

            monkeypatch.setenv("TARGET_TOKEN", LONG)
            assert client.post("configs", json=named).status_code == 200
    finally:
        repo.engine.dispose()
    assert len(hits) == sent


def test_a_session_value_is_judged_by_how_it_is_used(tmp_path, monkeypatch):
    """A session does not say whether its value will be a password or a username."""
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "sessions.db"))
    repo = Repository.open()
    try:
        _, _, config = configured(repo)
        with TestClient(create_app(repo), base_url="http://127.0.0.1/api/v1/") as client:
            short = client.post("sessions", json={"value": "zq7"}).json()["reference"]
            long = client.post("sessions", json={"value": LONG}).json()["reference"]

            def post(path, username, password):
                data = config.model_dump(mode="json", by_alias=True)
                values = {"username": username, "password": password}
                data["auth"] = {"kind": "basic", "values": values}
                body = {"name": "basic", "config": data} if path == "configs" else data
                return client.post(path, json=body)

            for path in ("configs", "runs"):
                response = post(path, long, short)
                assert response.status_code == 422, path
                message = "Credential 'password' is shorter than 8 characters"
                assert response.json() == {"detail": message}
            assert repo.runs(None) == [] and repo.configs(None) == []
            assert post("configs", short, long).status_code == 200
    finally:
        repo.engine.dispose()
