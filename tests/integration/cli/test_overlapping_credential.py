"""A credential can overlap the tool's own times, identifiers and counts.

Masking applies to what the target and the user supplied, never to the finished file.
"""

import json
import subprocess
import sys
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import pytest

from api_sentinel.cli.output import load_archive, read_report

FORMATS = "json,md,html,junit,sarif,csv,curl,pytest"
DOC = {
    "openapi": "3.0.3",
    "info": {"title": "Short", "version": "1"},
    "paths": {
        "/x": {
            "get": {
                "operationId": "read",
                "parameters": [
                    {
                        "in": "query",
                        "name": "code",
                        "required": True,
                        "schema": {"type": "string", "enum": ["a"]},
                    }
                ],
                "responses": {"200": {"description": "ok"}},
            }
        }
    },
}


@pytest.fixture(params=["%Y%m%d", "%Y-%m-"], ids=["number", "part-of-every-time"])
def target(request, tmp_path, monkeypatch):
    # Eight characters each. The second occurs in every timestamp of the run.
    secret = datetime.now(UTC).strftime(request.param)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            sent = self.headers.get("Authorization", "").removeprefix("Bearer ")
            code = parse_qs(urlsplit(self.path).query).get("code", [""])[0]
            pin = int(sent) if sent.isdigit() else sent
            body = {"echo": sent, "code": code, "note": f"pin={sent};", "pin": pin}
            data = json.dumps(body).encode()
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("X-Echo", sent)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TARGET_PIN", secret)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "overlap.db"))
    (tmp_path / "spec.json").write_text(json.dumps(DOC))
    (tmp_path / "config.toml").write_text("[limits]\nrate_limit_rps = 100\n")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}", secret, tmp_path
        server.shutdown()
        thread.join()


def cli(*args, expected):
    result = subprocess.run(
        [str(Path(sys.executable).with_name("api-sentinel")), *args],
        capture_output=True,
        check=False,
        timeout=60,
        text=True,
    )
    assert result.returncode == expected, result.stderr[-800:]
    return result


def captured(case):
    """Every field of a case that the target or the sent request filled."""
    request, response = case.request, case.response
    return json.dumps(
        [request.path, request.query, request.headers, request.cookies, request.body]
        + [response.headers, response.body]
        + [check.message for check in case.checks]
    )


@pytest.mark.parametrize("saved", [False, True], ids=["files", "stored"])
def test_machine_exports_stay_valid_and_captures_masked(target, saved):
    url, secret, root = target
    args = ["test", "spec.json", "--config", "config.toml", "--base-url", url]
    args += ["--auth", "bearer:env:TARGET_PIN", "--seed", "42", "--max-examples", "2"]
    args += ["--strategies", "positive", "--report-dir", "out", "--format", FORMATS]
    cli(*args, *(["--save"] if saved else []), expected=1)
    out = root / "out"
    report, cases = load_archive(out / "run.json")  # Both files must satisfy their contracts.
    assert report.failures and cases
    by_id = {case.id: case for case in cases}
    for failure in report.failures:
        case = by_id[failure.original_case_id]  # References survive masking.
        assert failure.run_id == case.run_id == report.run.id
        assert failure.timestamp == case.timestamp
        assert report.run.started_at <= case.timestamp <= report.run.finished_at
        assert failure.group_id in {group.id for group in report.groups}
    for case in cases:
        assert secret not in captured(case)
        assert case.response.body["echo"] == "[REDACTED]"
        assert case.response.body["note"] == "pin=[REDACTED];"
        assert case.response.body["pin"] == "[REDACTED]"  # A numeric echo is masked too.
        assert case.response.headers["x-echo"] == "[REDACTED]"
        assert case.request.query == {"code": "a"}
    for text in ("run.json", "run.sarif"):
        json.loads((out / text).read_bytes())
    for name in ("run.md", "run.html", "run.xml", "run.csv", "run.sh", "test_run.py"):
        matches = list(out.glob(name))
        for path in matches:
            body = path.read_text()
            assert f"pin={secret}" not in body and f'"{secret}"' not in body, name
    cli("compare", "out/run.json", "out/run.json", expected=0)
    if saved:
        exported = cli("report", report.run.id, "--format", "json", expected=0).stdout
        (root / "stored.json").write_text(exported)
        again = read_report(root / "stored.json")
        assert again.run.id == report.run.id and again.run.started_at == report.run.started_at
        assert {f.id for f in again.failures} == {f.id for f in report.failures}
        compared = cli(
            "compare", report.run.id, report.run.id, "--stored", "--json", expected=0
        ).stdout
        assert {c["case_id"] for c in json.loads(compared)["persistent"]} <= set(by_id)
