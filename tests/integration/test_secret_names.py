"""R-06: names that look like secrets are part of the specification, not values to mask."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from typer.testing import CliRunner

from api_sentinel.cli import main
from api_sentinel.cli.configuration import config_for
from api_sentinel.server.ingestion import registry
from api_sentinel.server.runs import spawn_worker
from api_sentinel.store.repo import Repository
from tests.unit.store.test_repository import version

DOC = {
    "openapi": "3.0.3",
    "info": {"title": "Sign in", "version": "1"},
    "paths": {
        "/auth/token": {
            "get": {
                "operationId": "readToken",
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/Token"}}
                        },
                    },
                    "404": {"$ref": "#/components/responses/TokenMissing"},
                },
            }
        }
    },
    "components": {
        "responses": {"TokenMissing": {"description": "No such token"}},
        "schemas": {
            "Token": {
                "type": "object",
                "required": ["token_type"],
                "properties": {
                    "token_type": {"type": "string", "enum": ["bearer", "mac"], "default": "bearer"}
                },
            }
        },
    },
}


@pytest.fixture
def signin(tmp_path, monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        kind = "bearer"

        def log_message(self, *args):
            pass

        def do_GET(self):
            body = json.dumps({"token_type": self.kind}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "names.db"))
    (tmp_path / "spec.json").write_text(json.dumps(DOC))
    (tmp_path / "config.toml").write_text(
        "seed = 7\n[limits]\nrate_limit_rps = 100\nmax_examples_per_op = 3\n"
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}", Handler
        server.shutdown()
        thread.join()


@pytest.mark.parametrize("kind,failing", [("bearer", False), ("cookie", True)])
def test_secret_named_path_component_and_enum_agree_in_cli_and_worker(signin, kind, failing):
    url, handler = signin
    handler.kind = kind
    result = CliRunner().invoke(
        main.app,
        ["test", "spec.json", "--config", "config.toml", "--base-url", url]
        + ["--strategies", "positive", "--json"],
    )
    assert result.exit_code == int(failing), (result.output, result.exception)
    cli = json.loads(result.stdout)

    repo = Repository.open()
    try:
        project = repo.create_project("Names")
        saved = version(repo, project, DOC)
        config = config_for(
            {
                "project_id": project.id,
                "spec_version_id": saved.id,
                "seed": 7,
                "limits": {"rate_limit_rps": 100, "max_examples_per_op": 3},
            },
            base_url=url,
            strategies="positive",
        )
        run = repo.create_run(config).id
        repo.mark_running(run)
        assert spawn_worker(repo, run).wait(timeout=60) == 0
        report = repo.report(run)
        assert report.run.status == cli["run"]["status"] == "completed"
        assert report.run.cases == cli["run"]["cases"] > 0
        found = {(f.category, f.classification, f.fingerprint) for f in report.failures}
        assert found == {
            (f["category"], f["classification"], f["fingerprint"]) for f in cli["failures"]
        }
        assert bool(found) is failing
    finally:
        repo.engine.dispose()


def test_stored_specification_keeps_everything_but_secret_samples(tmp_path, monkeypatch):
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "stored.db"))
    repo = Repository.open()
    try:
        saved = version(repo, repo.create_project("Names"), DOC)
        assert repo.document(saved.id) == DOC
        (stored,) = repo.operations(saved.id)
        (original,) = registry(DOC)
        assert stored.responses == original.responses
    finally:
        repo.engine.dispose()
