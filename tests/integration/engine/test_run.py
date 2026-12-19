import json
import multiprocessing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4

import psutil
import pytest

from api_sentinel.contracts import RunConfig
from api_sentinel.engine.orchestrator import run
from api_sentinel.security.targets import Pins
from api_sentinel.spec.validate import load
from api_sentinel.worker import main, recover

DOC = {
    "openapi": "3.0.3",
    "info": {"title": "test", "version": "1"},
    "servers": [{"url": "https://example.invalid"}],
    "paths": {
        "/x": {
            "post": {
                "operationId": "send",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {"type": "integer", "minimum": 0, "maximum": 1000},
                            "example": 1,
                        }
                    },
                },
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {"application/json": {"schema": {"type": "object"}}},
                    }
                },
            }
        }
    },
}


class Memory:
    run_id = "r"

    def __init__(self, root):
        self.events = []
        self.cases = []
        self.failures = []
        self.config = RunConfig.model_validate(
            {
                "project_id": "p",
                "spec_version_id": "s",
                "seed": 42,
                "target": {
                    "name": "test",
                    "base_url": root,
                    "env_kind": "local",
                    "allowed_methods": ["POST"],
                    "authorized_by": "QA",
                    "authorized_at": "2025-01-01T00:00:00Z",
                },
                "limits": {"rate_limit_rps": 200, "max_examples_per_op": 5},
            }
        )
        self.stop = 10001
        self.sessions = {}
        self.rows = []

    def event(self, event):
        self.events.append(event)

    def summary(self, row):
        self.rows.append(row)

    def case(self, case):
        self.cases.append(case)

    def failure(self, a, b):
        self.failures.append((a, b))

    def cancelled(self):
        return len(self.cases) >= self.stop

    def group_count(self):
        return len(self.failures)

    def document(self, _):
        return DOC

    def worker_inputs(self, _):
        return self.config, self, self.sessions

    def abandoned(self):
        return self.rows[:1]

    def mark_interrupted(self, row):
        self.interrupted = row

    def execute(self, **kw):
        return run(self.config, self, session=self.sessions, **kw)


@pytest.fixture
def fixture():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            calls.append((self.path, self.headers, monotonic()))
            status = 200
            content = b"{}"
            headers = {"Content-Type": "application/json"}
            if self.path == "/spec":
                content = json.dumps(
                    DOC | {"components": {"schemas": {"X": {"$ref": "schema"}}}}
                ).encode()
            elif self.path == "/schema":
                content = b'{"type":"string"}'
            elif self.path == "/token":
                content = json.dumps(
                    {"access_token": sink.sessions["token"] + str(len(calls))}
                ).encode()
            elif sink.variant == "oauth":
                if len(calls) == 2:
                    status = 401
                content = json.dumps(
                    {
                        "echo": self.headers.get("Authorization"),
                        "password": sink.sessions["password"],
                    }
                ).encode()
            elif sink.variant == "timeout":
                sleep(0.15)
            elif sink.variant == "throttle":
                status = 503
                headers["Retry-After"] = "1"
            elif sink.variant == "redirect":
                status = 302
                headers["Location"] = "/other"
            elif sink.variant == "large":
                content = b"x" * 80000
            elif sink.variant == "failure":
                status = 500
            elif sink.variant == "negative":
                status = 400
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(content)
            except BrokenPipeError:
                pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", "0")))
            self.do_GET()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    sink = Memory(f"http://127.0.0.1:{server.server_port}")
    sink.calls = calls
    sink.variant = ""
    yield sink
    server.shutdown()
    server.server_close()
    thread.join()


def test_run(fixture):
    sink = fixture
    result = sink.execute()
    assert result.status == "completed" and result.cases == 6 and not result.failures
    assert len(sink.calls) == 6 and result.config.engine_versions and result.environment["python"]
    assert [e.seq for e in sink.events] == list(range(1, len(sink.events) + 1))
    assert [e.payload["cases"] for e in sink.events if e.type == "progress"] == list(range(1, 7))
    assert all(c.response.status == 200 for c in sink.cases)
    recover(sink)
    assert sink.interrupted.status == "interrupted" and len(sink.cases) == 6


def test_fetch(fixture):
    root = str(fixture.config.target.base_url)
    with pytest.raises(ValueError):
        load(root + "spec", url=True)
    with pytest.raises(ValueError, match="blocked"):
        load(root + "spec", url=True, pins=Pins(True))
    doc = load(root + "spec", url=True, pins=Pins(True), hosts=("127.0.0.1",))
    assert doc["x-sentinel-files"]["1"]["type"] == "string"
    fixture.variant = "redirect"
    with pytest.raises(ValueError):
        load(root + "redirect", url=True, pins=Pins(True))
    assert fixture.calls[-1][0] == "/redirect"


def test_cancel(fixture):
    fixture.stop = 2
    assert main("r", fixture) == 0
    assert len(fixture.calls) == 2 and fixture.events[-1].type == "run_cancelled"


def test_budget(fixture):
    fixture.config.limits.max_requests_total = 3
    assert fixture.execute().cases == 3
    assert fixture.events[-1].payload["reason"] == "requests" and len(fixture.calls) == 3


def test_rate(fixture):
    fixture.config.limits.rate_limit_rps = 4
    fixture.config.limits.max_examples_per_op = 12
    assert fixture.execute().cases == 13
    duration = fixture.calls[-1][2] - fixture.calls[0][2]
    assert duration >= 2.95 and 12 / duration <= 4.4


@pytest.mark.parametrize("variant", ["timeout", "throttle", "offline"])
def test_environment(fixture, variant):
    fixture.variant = variant
    fixture.config.strategies.positive.enabled = False
    if variant == "offline":
        fixture.config.target.base_url = "http://127.0.0.1:1"
    if variant == "timeout":
        fixture.config.limits.request_timeout_s = 0.03
    result = fixture.execute()
    assert result.failures == 1 and fixture.cases[0].checks[0].name == "environment"
    assert (
        next(e for e in fixture.events if e.type == "failure").payload["classification"]
        == "environment"
    )


@pytest.mark.parametrize("variant", ["large", "redirect"])
def test_response(fixture, variant):
    fixture.variant = variant
    fixture.config.strategies.positive.enabled = False
    fixture.execute()
    assert len(fixture.calls) == 1
    response = fixture.cases[0].response
    if variant == "large":
        assert response.body_truncated and response.body is None
    else:
        assert response.status == 302


def test_oauth(fixture, caplog):
    sink = fixture
    sink.variant = "oauth"
    sink.sessions = {k: uuid4().hex for k in ("token", "password", "id")}
    sink.config.strategies.positive.enabled = False
    sink.config.target.extra_allowed_hosts = ["127.0.0.1"]
    sink.config.auth = {
        "kind": "oauth2_cc",
        "values": {"client_id": "session:id", "client_secret": "session:password"},
        "token_url": str(sink.config.target.base_url) + "token",
    }
    assert sink.execute().cases == 1
    assert [c[0] for c in sink.calls] == ["/token", "/x", "/token", "/x"]
    assert sink.calls[1][1]["Authorization"] != sink.calls[3][1]["Authorization"]
    persisted = str([sink.rows, sink.events, sink.cases, sink.failures, caplog.text])
    assert all(value not in persisted for value in sink.sessions.values())


def test_minimize(fixture):
    fixture.variant = "failure"
    fixture.config.strategies.examples.enabled = False
    assert fixture.execute().failures == 1
    first, final = fixture.failures[0]
    assert first.id == fixture.cases[0].id and final and final.request.body == 0


def worker_fixture(root):
    sink = Memory(root)
    doc = json.loads(json.dumps(DOC))
    doc["paths"]["/x"]["post"]["requestBody"]["content"]["application/json"]["schema"][
        "maximum"
    ] = 1000000
    sink.document = lambda _: doc
    sink.config.strategies.examples.enabled = False
    sink.config.limits.max_examples_per_op = sink.config.limits.max_requests_total = 2000
    assert main("r", sink) == 0
    assert len(sink.cases) == 2000


@pytest.mark.slow
def test_memory(fixture):
    worker = multiprocessing.get_context("spawn").Process(
        target=worker_fixture, args=(str(fixture.config.target.base_url),)
    )
    worker.start()
    process = psutil.Process(worker.pid)
    peak = 0
    try:
        while worker.is_alive():
            try:
                peak = max(peak, process.memory_info().rss)
            except psutil.NoSuchProcess:
                break
            worker.join(0.01)
    finally:
        worker.join(1)
        if worker.is_alive():
            worker.terminate()
            worker.join()
    assert worker.exitcode == 0 and len(fixture.calls) == 2000
    print("Peak sampled worker RSS", peak)
    assert 0 < peak < 600_000_000


@pytest.mark.parametrize("phase", ["negative", "boundary"])
def test_phase(fixture, phase):
    fixture.config.strategies.examples.enabled = fixture.config.strategies.positive.enabled = False
    getattr(fixture.config.strategies, phase).enabled = True
    fixture.config.limits.max_examples_per_op = 25
    fixture.variant = "negative"
    fixture.document = lambda _: json.loads(json.dumps(DOC))
    doc = fixture.document(None)
    doc["paths"]["/x"]["post"]["responses"]["400"] = {"description": "invalid"}
    fixture.document = lambda _: doc
    result = fixture.execute()
    assert result.status == "completed" and result.cases
    assert all(c.kind == phase for c in fixture.cases)
    if phase == "negative":
        assert not result.failures


def test_runtime(fixture):
    fixture.config.limits.max_run_seconds = 1
    fixture.config.limits.rate_limit_rps = 0.1
    result = fixture.execute()
    assert result.cases == 1 and fixture.events[-1].payload["reason"] == "time"


def test_oversized(fixture):
    fixture.config.limits.max_request_bytes = 1
    fixture.execute()
    assert not fixture.calls


def test_safety(fixture):
    fixture.config.selection.exclude = ["send"]
    assert not fixture.execute().cases and not fixture.calls


def test_anonymous(fixture):
    doc = json.loads(json.dumps(DOC))
    doc["components"] = {
        "securitySchemes": {"access": {"type": "apiKey", "in": "header", "name": "X-Access"}}
    }
    doc["security"] = [{"access": []}]
    fixture.document = lambda _: doc
    fixture.config.strategies.positive.enabled = False
    assert fixture.execute().failures == 1
    assert len(fixture.calls) == 1 and "X-Access" not in fixture.calls[0][1]
    assert any(c.name == "ignored_auth" and c.result == "fail" for c in fixture.cases[0].checks)


def test_concurrency_and_hooks(fixture):
    fixture.config.limits.concurrency = 32
    fixture.config.strategies.stateful.enabled = fixture.config.strategies.performance.enabled = (
        True
    )
    phases = []

    def hook(execution, registry):
        assert registry.operations["send"]
        phases.append(execution.budget.count)

    result = fixture.execute(hooks={"stateful": hook, "performance": hook})
    assert phases == [6, 6] and result.status == "completed"
    assert [e.payload["phase"] for e in fixture.events if e.type == "phase_started"] == [
        "examples",
        "positive",
        "stateful",
        "performance",
    ]
    assert [c.phase for c in fixture.cases] == ["examples"] + ["positive"] * 5
    fixture.config.limits.concurrency = 33
    with pytest.raises(ValueError):
        fixture.execute()


def test_dns_failure(fixture, monkeypatch):
    import socket

    def missing(*args, **kw):
        raise socket.gaierror()

    monkeypatch.setattr(socket, "getaddrinfo", missing)
    assert (
        fixture.execute().status == "error"
        and fixture.events[-1].payload["reason"] == "environment"
    )
    assert not fixture.calls
