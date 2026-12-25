"""I-35: a custom header may be named like a field of a record. Runs are saved and exported."""

import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from api_sentinel.cli import main
from api_sentinel.server.app import create_app
from api_sentinel.store.repo import Repository

VALUE = "header-value-canary-417"
SPEC = {
    "openapi": "3.0.3",
    "info": {"title": "Items", "version": "1"},
    "paths": {
        "/items": {"get": {"operationId": "list", "responses": {"200": {"description": "ok"}}}}
    },
}


class Broken(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(500)
        self.send_header("Content-Length", "0")
        self.end_headers()


@pytest.fixture
def broken_url():
    with ThreadingHTTPServer(("127.0.0.1", 0), Broken) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}"
        server.shutdown()


@pytest.mark.parametrize("name", ["Seed", "seed", "Method", "Status", "Total"])
def test_a_saved_run_exports_with_a_header_named_like_a_field(
    name, broken_url, tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "named.db"))
    monkeypatch.setenv("I35_VALUE", VALUE)
    (tmp_path / "spec.json").write_text(json.dumps(SPEC))
    (tmp_path / "sentinel.toml").write_text(
        "seed = 7\n[limits]\nmax_examples_per_op = 2\nrate_limit_rps = 200\n"
        f'[auth]\nkind = "headers"\n[auth.values]\n{name} = "env:I35_VALUE"\n'
    )
    runner = CliRunner()
    command = ["test", "spec.json", "--base-url", broken_url, "--save", "--json", "--quiet"]
    result = runner.invoke(main.app, command)
    assert result.exit_code == 1, (result.output, result.exception)
    saved = json.loads(result.stdout)
    run_id, failure_id = saved["run"]["id"], saved["failures"][0]["id"]
    outputs = [result.stdout]
    for fmt in ("json", "md", "html", "junit", "sarif", "csv", "curl", "pytest"):
        exported = runner.invoke(main.app, ["report", run_id, "--format", fmt])
        assert exported.exit_code == 0, (fmt, exported.output, exported.exception)
        outputs.append(exported.stdout)

    repo = Repository.open()
    try:
        with TestClient(create_app(repo), base_url="http://127.0.0.1") as client:
            for fmt in ("json", "curl", "pytest"):
                exported = client.get(
                    f"/api/v1/failures/{failure_id}/export", params={"format": fmt}
                )
                assert exported.status_code == 200, (fmt, exported.text)
                outputs.append(exported.text)
            events = client.get(f"/api/v1/runs/{run_id}/events")
            outputs.append(events.text)
        (case, *_) = repo.cases(run_id)
        assert case.request.headers[name] == "[REDACTED]"
        assert (case.request.method, case.response.status) == ("GET", 500)
    finally:
        repo.engine.dispose()

    started = next(line for line in events.text.splitlines() if '"run_started"' in line)
    assert json.loads(started.removeprefix("data: "))["payload"]["seed"] == 7
    assert not [text for text in outputs if VALUE in text]
    with sqlite3.connect(tmp_path / "named.db") as database:
        assert VALUE not in "\n".join(database.iterdump())
