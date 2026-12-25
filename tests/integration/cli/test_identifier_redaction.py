"""Identifiers are public. Secrets, and the header that carries an identifier, are not (D-log-54).

The target sends every credential it receives back in as many places as it can.
"""

import json
from base64 import b64decode, b64encode
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from api_sentinel.cli import main
from api_sentinel.cli.output import load_archive
from api_sentinel.server.app import create_app
from api_sentinel.store.repo import Repository

IDENTIFIER = "zq7"  # Three characters: far below the minimum for a secret.
PASSWORD = "canary-password-31"
TOKEN = "canary-access-token-58"
MASK = "[REDACTED]"
FORMATS = ["json", "md", "html", "junit", "sarif", "csv", "curl", "pytest"]
PAIR = b64encode(f"{IDENTIFIER}:{PASSWORD}".encode()).decode()

DOC = {
    "openapi": "3.0.3",
    "info": {"title": "Identifiers", "version": "1"},
    "paths": {
        "/x": {
            "get": {
                "operationId": "read",
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    # Fails, so there are findings to export and replay.
                                    "properties": {"count": {"type": "integer"}},
                                }
                            }
                        },
                    }
                },
            }
        }
    },
}

AUTH = {
    "basic": """
[auth]
kind = "basic"
[auth.values]
username = "env:CALLER"
password = "env:PROOF"
""",
    "oauth2_cc": """
[auth]
kind = "oauth2_cc"
token_url = "{url}/token"
[auth.values]
client_id = "env:CALLER"
client_secret = "env:PROOF"
""",
    "headers": """
[auth]
kind = "headers"
[auth.values]
X-Tenant-ID = {{ ref = "env:CALLER", secret = false }}
X-Service-Key = "env:PROOF"
""",
}


@pytest.fixture
def target(tmp_path, monkeypatch):
    token_requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, body, headers=()):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            for name, value in headers:
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            token_requests.append(self.headers.get("Authorization", ""))
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.reply({"access_token": TOKEN, "expires_in": 300})

        def do_GET(self):
            sent = self.headers.get("Authorization", "")
            tenant = self.headers.get("X-Tenant-ID", "")
            key = self.headers.get("X-Service-Key", "")
            # A resource server can know the header its token endpoint received.
            earlier = token_requests[-1] if token_requests else ""
            who = tenant
            if sent.startswith("Basic "):
                who = b64decode(sent.split()[1]).decode().partition(":")[0]
            elif earlier:
                who = b64decode(earlier.split()[1]).decode().partition(":")[0]
            body = {
                "who": who,
                "authorization": sent,
                "copy": sent,
                "sentence": f"sent {sent} after {earlier}",
                "part": [value.split()[-1] for value in (sent, earlier) if value],
                "key": key,
                "count": f"{sent} {earlier} {key}",
            }
            echoes = [("Authorization", sent), ("X-Echo", sent), ("X-Earlier", earlier)]
            self.reply(body, [*echoes, ("X-Key-Echo", key)])

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "identifiers.db"))
    monkeypatch.setenv("CALLER", IDENTIFIER)
    monkeypatch.setenv("PROOF", PASSWORD)
    (tmp_path / "spec.json").write_text(json.dumps(DOC))
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}", tmp_path
        server.shutdown()
        thread.join()


def configure(root, url, kind):
    (root / "config.toml").write_text(
        f'[target]\nbase_url = "{url}"\nextra_allowed_hosts = ["127.0.0.1"]\n'
        "[limits]\nrate_limit_rps = 100\n" + AUTH[kind].format(url=url)
    )


def forbidden(kind):
    """What no output may contain. The encoded pair is the identifier inside Authorization."""
    encoded = {"basic": [PAIR], "oauth2_cc": [PAIR, TOKEN], "headers": []}[kind]
    return [PASSWORD, *encoded]


def scan(outputs, kind):
    assert outputs
    for name, data in outputs.items():
        text = data.decode("utf-8", "replace") if isinstance(data, bytes) else data
        for secret in forbidden(kind):
            for form in (secret, quote(secret, safe="")):
                assert form.lower() not in text.lower(), (name, forbidden(kind).index(secret))


def cli(outputs, name, *args, expected=(0, 1)):
    result = CliRunner().invoke(main.app, list(args))
    assert result.exit_code in expected, (name, result.exit_code, result.exception)
    outputs[f"{name}.stdout"] = result.stdout
    outputs[f"{name}.stderr"] = result.stderr
    return result


def database(root, outputs):
    for path in root.glob("identifiers.db*"):
        outputs[path.name] = path.read_bytes()


def check_cases(cases, kind):
    assert cases
    for case in cases:
        response = case.response
        assert response is not None and response.status == 200
        for headers in (case.request.headers, response.headers):
            for name, value in headers.items():
                if name.casefold() in ("authorization", "x-service-key"):
                    assert value == MASK, name
        # The identifier is not masked where it stands alone.
        assert response.body["who"] == IDENTIFIER
        # The echo arrived, and what carried a secret in it is masked.
        if kind == "headers":
            assert response.body["key"] == MASK
        else:
            assert response.body["authorization"] == MASK
            assert response.body["sentence"].startswith("sent ")
            assert MASK in response.body["sentence"] and MASK in response.body["copy"]
        if kind == "headers":
            assert case.request.headers["X-Tenant-ID"] == IDENTIFIER
            assert case.request.headers["X-Service-Key"] == MASK
        else:
            assert case.request.headers["Authorization"] == MASK


@pytest.mark.parametrize("kind", ["basic", "oauth2_cc", "headers"])
def test_identifiers_are_public_and_nothing_else_is(target, kind):
    url, root = target
    configure(root, url, kind)
    outputs: dict[str, str | bytes] = {}

    run = ["test", "spec.json", "--config", "config.toml", "--seed", "7", "--max-examples", "2"]
    run += ["--strategies", "positive", "--save"]
    cli(outputs, "test", *run, "--report-dir", "out", "--format", ",".join(FORMATS), expected=(1,))
    for path in Path(root / "out").iterdir():
        outputs[f"out/{path.name}"] = path.read_bytes()
    report, cases = load_archive(root / "out" / "run.json")
    check_cases(cases, kind)
    assert report.failures

    run_id, failure = report.run.id, report.failures[0].id
    for form in FORMATS:
        cli(outputs, f"report-{form}", "report", run_id, "--format", form)
    for form in ("json", "curl", "pytest"):
        args = ["report", run_id, "--failure-id", failure, "--format", form]
        cli(outputs, f"failure-{form}", *args)
    (root / "failure.json").write_text(outputs["failure-json.stdout"])
    cli(outputs, "replay", "replay", "failure.json", "--config", "config.toml")
    cli(outputs, "compare-stored", "compare", run_id, run_id, "--stored", "--replay", "--json")
    cli(outputs, "compare-files", "compare", "out/run.json", "out/run.json", "--json")
    database(root, outputs)

    repo = Repository.open()
    try:
        config = repo.run(run_id).config.model_dump(mode="json", by_alias=True)
        with TestClient(create_app(repo), base_url="http://127.0.0.1/api/v1/") as client:
            # A second run, started over the API with session values and its own worker.
            sessions = {}
            for key, value in (("CALLER", IDENTIFIER), ("PROOF", PASSWORD)):
                response = client.post("sessions", json={"value": value})
                assert response.status_code == 200
                sessions[f"env:{key}"] = response.json()["reference"]
            for name, reference in config["auth"]["values"].items():
                if isinstance(reference, str):
                    config["auth"]["values"][name] = sessions[reference]
                else:
                    reference["ref"] = sessions[reference["ref"]]
            started = client.post("runs", json=config)
            assert started.status_code == 200, started.text
            second = started.json()["id"]
            deadline = monotonic() + 60
            while client.get(f"runs/{second}").json()["status"] in ("queued", "running"):
                assert monotonic() < deadline
                sleep(0.1)
            assert client.get(f"runs/{second}").json()["status"] == "completed"
            check_cases(repo.cases(second), kind)

            paths = ["runs", "failures", "groups"]
            for identifier in (run_id, second):
                base = f"runs/{identifier}"
                paths += [base, f"{base}/cases", f"{base}/failures", f"{base}/coverage"]
                paths += [f"{base}/events", f"reports/{identifier}"]
                paths += [f"reports/{identifier}/export?format={form}" for form in FORMATS]
            for item in repo.failures(run_id=second)[:1]:
                paths.append(f"failures/{item.id}")
                for form in ("json", "curl", "pytest"):
                    paths.append(f"failures/{item.id}/export?format={form}")
            for path in paths:
                response = client.get(path)
                assert response.status_code == 200, (path, response.text[:200])
                outputs[f"api/{path}"] = response.content
            replayed = client.post(f"failures/{repo.failures(run_id=second)[0].id}/replay")
            assert replayed.status_code == 200, replayed.text[:200]
            outputs["api/replay"] = replayed.content
    finally:
        repo.engine.dispose()
    database(root, outputs)

    scan(outputs, kind)
    assert IDENTIFIER.encode() in outputs["out/run.corpus.json"]
