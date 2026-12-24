"""Step 8 R-04, R-05 and R-07: input errors, loopback privileges and exported sequence steps."""

import json
import os
import socket
import subprocess
import sys
from uuid import uuid4

import pytest

from api_sentinel.cli.configuration import config_for
from api_sentinel.contracts.config import WRITABLE
from api_sentinel.reports.reproduction import ReplayCase
from api_sentinel.security.targets import Pins, authorize
from tests.integration.cli.test_step5_cli import invoke, workspace
from tests.integration.engine.scripted import serve

__all__ = ["workspace"]
SPEC = {
    "openapi": "3.0.3",
    "info": {"title": "Items", "version": "1"},
    "paths": {"/items": {"get": {"operationId": "list", "responses": {"200": {}}}}},
}
SPEC["paths"]["/items"]["get"]["responses"]["200"]["description"] = "ok"


@pytest.mark.parametrize(
    ("text", "place"),
    [
        ("cases:\n  - operation: list\n    headers: {{X-Key: {0}\n", "line 4, column 1"),
        ("cases:\n  - operation: list\n    query: !!python/{0} {0}\n", "line 3, column 12"),
        ("cases:\n  - {0}\n", "case 1"),
        ("cases:\n  - {{query: {{a: {0}}}}}\n", "case 1"),
        ("cases: {0}\n", "cases"),
        ("cases:\n  - {{operation: list, {0}: 1}}\n", "case 1"),
    ],
    ids=["syntax", "tag", "scalar", "no-operation", "not-a-list", "unknown-field"],
)
def test_a_bad_case_file_is_an_input_error_that_quotes_nothing(workspace, text, place):
    canary = "canary" + uuid4().hex
    (workspace / "spec.json").write_text(json.dumps(SPEC))
    (workspace / "cases.yaml").write_text(text.format(canary))
    command = [sys.executable, "-c", "from api_sentinel.cli.main import app; app()"]
    command += ["test", "spec.json", "--base-url", "http://127.0.0.1:9"]
    command += ["--auth", "bearer:env:STEP8_KEY", "--user-yaml", "cases.yaml"]
    done = subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "STEP8_KEY": canary},
    )
    leaked = canary in done.stdout + done.stderr
    assert not leaked, "the case file reached the terminal"
    assert done.returncode == 2 and "Traceback" not in done.stderr
    assert place in done.stderr


def answers(monkeypatch, address):
    lookups = []

    def lookup(host, port, **_):
        lookups.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    return lookups


@pytest.mark.parametrize("host", ["localhost", "localhost.", "LOCALHOST"])
@pytest.mark.parametrize("approved", [None, True])
def test_localhost_that_resolves_elsewhere_is_refused(workspace, monkeypatch, host, approved):
    lookups = answers(monkeypatch, "93.184.216.34")
    config = config_for({}, base_url=f"http://{host}:8080", authorized=approved)
    with pytest.raises(ValueError, match="localhost"):
        authorize(config, Pins(private=True))
    assert len(lookups) == 1


@pytest.mark.parametrize("host", ["localhost", "127.0.0.2", "127.9.8.7", "[::1]"])
def test_every_loopback_address_gets_the_local_defaults(workspace, monkeypatch, host):
    address = "127.0.0.1" if host == "localhost" else host.strip("[]")
    lookups = answers(monkeypatch, address)
    config = config_for({}, base_url=f"http://{host}:8080")
    assert config.target.env_kind == "local" and config.target.allowed_methods == list(WRITABLE)
    assert authorize(config, Pins(private=True)).address == address
    assert len(lookups) == 1


@pytest.mark.parametrize("host", ["localhost.example", "10.0.0.1", "127.0.0.1.example"])
def test_other_hosts_still_need_approval(workspace, host):
    with pytest.raises(ValueError, match="i-am-authorized"):
        config_for({}, base_url=f"http://{host}:8080")


def broken_shop():
    """Reading an item fails, so the stateful run has failures inside its sequences."""
    rows = {}

    def answer(method, path, body):
        key = path.rpartition("/")[2]
        if method == "POST":
            if not isinstance(body, dict) or not isinstance(body.get("name"), str):
                return 400, {}
            rows[str(len(rows) + 1)] = body
            return 201, {"id": len(rows), "name": body["name"]}
        if key not in rows:
            return 404, {}
        return 500, {}

    return answer


STATEFUL = json.loads(json.dumps(SPEC))
ITEM = {"type": "object", "properties": {"id": {"type": "integer"}, "name": {"type": "string"}}}
JSON = {"application/json": {"schema": ITEM}}
LINKS = {
    name: {"operationId": name, "parameters": {"item_id": "$response.body#/id"}}
    for name in ("read", "remove")
}
STATEFUL["paths"] = {
    "/items": {
        "post": {
            "operationId": "create",
            "requestBody": {"required": True, "content": JSON},
            "responses": {
                "201": {"description": "new", "content": JSON, "links": LINKS},
                "400": {"description": "bad"},
            },
        }
    },
    "/items/{item_id}": {
        "parameters": [
            {"in": "path", "name": "item_id", "required": True, "schema": {"type": "integer"}}
        ],
        **{
            method: {
                "operationId": name,
                "responses": {"200": {"description": "ok"}, "404": {"description": "gone"}},
            }
            for method, name in (("get", "read"), ("delete", "remove"))
        },
    },
}


def test_exports_never_run_one_step_of_a_sequence(workspace, monkeypatch):
    monkeypatch.setenv("STEP8_KEY", "exported-key-value")
    (workspace / "spec.json").write_text(json.dumps(STATEFUL))
    common = ["--strategies", "stateful", "--auth", "bearer:env:STEP8_KEY", "--max-examples", "4"]
    with serve(broken_shop()) as (url, _):
        base = ["test", "spec.json", "--base-url", url, *common]
        saved = invoke(*base, "--save", "--report-dir", "out", "--format", "json,curl,pytest")
        secret = invoke(*base, "--include-secrets", "--yes-include-secrets", "--format", "curl")
    assert saved.exit_code == 1, saved.output
    report = json.loads((workspace / "out" / "run.json").read_text())
    failures = report["failures"]
    assert {f["operation_id"] for f in failures} >= {"read", "remove"}
    script = (workspace / "out" / "run.sh").read_text()
    module = (workspace / "out" / "run.py").read_text()
    singles = [
        invoke("report", report["run"]["id"], "--failure-id", item["id"], "--format", fmt)
        for item in failures[:2]
        for fmt in ("curl", "pytest")
    ]
    assert (secret.exit_code, [item.exit_code for item in singles]) == (1, [0] * 4)
    for text in (script, secret.output, *(item.output for item in singles[::2])):
        named = "replay-sequence" in text
        runnable = any(line.startswith("curl") for line in text.splitlines())
        assert (named, runnable) == (True, False)
    named = f"api-sentinel replay-sequence {report['run']['id']} " in script
    assert named
    for text in (module, *(item.output for item in singles[1::2])):
        cases = json.loads(eval_cases(text))
        assert cases and all("replay-sequence" in item["skip"] for item in cases)
        assert not any("method" in item for item in cases)


def eval_cases(text):
    import ast

    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and node.targets[0].id == "CASES":
            return ast.literal_eval(node.value.args[0])
    raise AssertionError("no cases")


def test_a_failure_outside_a_sequence_is_still_runnable():
    from api_sentinel.reports.render import failure_export
    from tests.unit.reports.test_exports import example

    item: ReplayCase = example()
    assert "\ncurl " in failure_export(item, "curl").content
    item.case.kind = item.case.phase = "stateful"
    item.case.request.method = "DELETE"
    assert "\ncurl " not in failure_export(item, "curl").content
