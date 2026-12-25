"""R-34: a request body that JSON cannot represent keeps its bytes.

Assertions compare lengths and digests, so a failure never prints a captured body.
"""

import json
import os
import subprocess
import sys
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from typer.testing import CliRunner

from api_sentinel.cli import main
from api_sentinel.server.services import Services
from api_sentinel.store.repo import Repository
from tests.integration.cli.test_replay_recurrence import DOC


def digest(raw):
    return len(raw), sha256(raw).hexdigest()


def undecodable(raw):
    try:
        raw.decode()
    except UnicodeDecodeError:
        return True
    return False


@pytest.fixture
def receiver():
    """Refuses a body it cannot decode without the documented reply, as the held-out API did."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            seen.append(raw)
            data = b"{}" if undecodable(raw) else b'{"message": "refused"}'
            self.send_response(400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        yield f"http://127.0.0.1:{server.server_port}", seen
        server.shutdown()


def test_a_minimized_undecodable_body_is_stored_exported_and_replayed_exactly(
    receiver, tmp_path, monkeypatch
):
    url, seen = receiver
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "raw.db"))
    document = json.loads(json.dumps(DOC))
    document["paths"]["/reservations"]["post"]["responses"]["400"]["content"] = {
        "application/json": {"schema": {"type": "object", "required": ["message"]}}
    }
    (tmp_path / "spec.json").write_text(json.dumps(document))
    (tmp_path / "sentinel.toml").write_text(
        f'base_url = "{url}"\nseed = 7\n[limits]\nmax_requests_total = 1000\n'
        "max_examples_per_op = 100\nrate_limit_rps = 200\n"
        '[checks]\nenabled = ["response_schema_conformance"]\n'
    )
    invoke = CliRunner().invoke
    args = ["test", "spec.json", "--strategies", "negative", "--report-dir", "out", "--save"]
    assert invoke(main.app, args).exit_code == 1
    [run_id] = {
        item["run_id"] for item in json.loads((tmp_path / "out/run.json").read_text())["failures"]
    }

    repo = Repository.open()
    try:
        [failure] = repo.failures(run_id=run_id)
        assert failure.minimized_case_id is not None
        assert failure.reproducibility == "deterministic"
        # The run ends with three replays of the minimized case.
        wire = seen[-1]
        assert undecodable(wire)
        seen.clear()
        Services(repo).replay(failure.id)
        assert list(map(digest, seen)) == [digest(wire)]
    finally:
        repo.engine.dispose()

    def export(form):
        done = invoke(main.app, ["report", run_id, "--format", form, "--failure-id", failure.id])
        assert done.exit_code == 0
        return done.stdout

    (tmp_path / "failure.json").write_text(export("json"))
    seen.clear()
    assert invoke(main.app, ["replay", "failure.json"]).exit_code == 1
    assert list(map(digest, seen)) == [digest(wire)]

    seen.clear()
    subprocess.run(["sh", "-c", export("curl")], check=True, capture_output=True, timeout=30)
    assert list(map(digest, seen)) == [digest(wire)]

    (tmp_path / "test_export.py").write_text(export("pytest"))
    seen.clear()
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_export.py"],
        capture_output=True,
        cwd=tmp_path,
        env={**os.environ, "API_SENTINEL_BASE_URL": url},
        timeout=60,
        check=False,
    )
    assert result.returncode == 1, "the exported test must fail while the defect is there"
    assert list(map(digest, seen)) == [digest(wire)]
