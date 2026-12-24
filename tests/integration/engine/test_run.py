import json
import multiprocessing
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
from time import monotonic, sleep
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

import psutil
import pytest

from api_sentinel.contracts import RunConfig
from api_sentinel.engine.orchestrator import run
from api_sentinel.security.credentials import WeakCredential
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
            if self.path == "/oversize":
                content = b"x" * (5 * 1024 * 1024 + 1)
            elif self.path == "/spec":
                content = json.dumps(
                    DOC | {"components": {"schemas": {"X": {"$ref": "schema"}}}}
                ).encode()
            elif self.path == "/schema":
                content = b'{"type":"string"}'
            elif self.path == "/token":
                content = json.dumps(
                    {"access_token": sink.sessions["token"] + str(len(calls))}
                ).encode()
            elif isinstance(sink.variant, int) and not self.headers.get("X-Access"):
                status = sink.variant
            elif sink.variant == "oauth":
                if len(calls) == 2:
                    status = 401
                content = json.dumps(
                    {
                        "echo": self.headers.get("Authorization"),
                        "password": sink.sessions["password"],
                    }
                ).encode()
            elif sink.variant == "overlap":
                with sink.lock:
                    sink.active += 1
                    sink.peak = max(sink.peak, sink.active)
                sleep(0.12)
                with sink.lock:
                    sink.active -= 1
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
            elif sink.variant == "shrink":
                obj = json.loads(sink.bodies[-1])
                if obj["trigger"] == "" and len(obj["items"]) >= 6:
                    status = 500
            elif sink.variant in ("shrink-query", "shrink-path"):
                url = urlsplit(self.path)
                values = parse_qs(url.query)
                text = values.get("q", [""])[0] if sink.variant == "shrink-query" else url.path[3:]
                if len(unquote(text)) >= 5:
                    status = 500
            elif sink.variant == "shrink-drift":
                size = len(unquote(parse_qs(urlsplit(self.path).query).get("q", [""])[0]))
                # Long and shortest failing inputs fail the same check in different places.
                if size >= 3:
                    content = json.dumps({"a" if size >= 5 else "b": "x"}).encode()
            elif sink.variant == "failure":
                status = 500
            elif sink.variant == "negative":
                status = 400
            self.send_response(status)
            for k, v in headers.items():
                self.send_header(k, v)
            self.end_headers()
            try:
                if sink.variant == "drip":
                    for _ in range(50):
                        self.wfile.write(b"x")
                        sleep(0.02)
                else:
                    self.wfile.write(content)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            sink.bodies.append(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            self.do_GET()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    sink = Memory(f"http://127.0.0.1:{server.server_port}")
    sink.calls = calls
    sink.bodies = []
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
    fixture.variant = "shrink"
    fixture.config.strategies.examples.enabled = False
    fixture.config.limits.max_examples_per_op = 100
    doc = shrink_document()
    fixture.document = lambda _: doc
    assert fixture.execute().failures == 1
    first, final = fixture.failures[0]
    assert first.id == next(c.id for c in fixture.cases if c.response.status == 500)
    assert final and final.request.body == {"trigger": "", "items": ["payload"] * 6}
    event = next(e.payload for e in fixture.events if e.type == "failure")
    assert event["original_case_id"] == first.id != final.id == event["minimized_case_id"]
    for name, record in [("original_size", first), ("minimized_size", final)]:
        body = record.request.body
        assert body["trigger"] == ""
        size = event[name]
        assert size["body"] == {
            "json_bytes": len(json.dumps(body, separators=(",", ":")).encode()),
            "nodes": 3 + len(body["items"]),
            "string_length": 7 * len(body["items"]),
        }
        assert size["total"] == {
            key: sum(size[part][key] for part in ("path", "query", "headers", "body"))
            for key in size["body"]
        }
    for part in ("body", "total"):
        before, after = event["original_size"][part], event["minimized_size"][part]
        assert all(before[k] > after[k] for k in before), part


@pytest.mark.parametrize("body", ["", ", body: " + "a" * 66000], ids=["absent", "truncated"])
def test_missing_metrics(fixture, body):
    fixture.variant = "failure"
    fixture.config.strategies.examples.enabled = fixture.config.strategies.positive.enabled = False
    assert fixture.execute(user_yaml="cases: [{operation: send" + body + "}]").failures == 1
    assert fixture.cases[0].request.body_truncated == bool(body)
    size = next(e.payload for e in fixture.events if e.type == "failure")["original_size"]
    if body:  # Truncated: the size is unknown.
        assert size["body"] == size["total"] == "unavailable"
    else:  # Nothing was sent.
        assert size["body"]["json_bytes"] == 0 < size["total"]["json_bytes"]
    assert size["headers"]["json_bytes"] > 0  # The parts that were captured are still measured.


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
    print("Fixture measurement only, peak sampled worker RSS", peak)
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
    import asyncio

    import schemathesis as st

    fixture.config.limits.concurrency = 2
    fixture.config.strategies.performance.enabled = True
    fixture.variant = "overlap"
    fixture.lock = Lock()
    fixture.active = fixture.peak = 0

    def hook(execution, registry):
        op = st.openapi.from_dict(DOC)["/x"]["POST"]

        async def schedule():
            await asyncio.gather(
                *(
                    asyncio.to_thread(
                        execution.send,
                        op.Case(body=n, media_type="application/json"),
                        registry.operations["send"],
                        "performance",
                    )
                    for n in range(8)
                )
            )

        asyncio.run(schedule())

    result = fixture.execute(hooks={"performance": hook})
    assert result.status == "completed" and result.cases == len(fixture.calls) == 14
    assert fixture.peak == 2
    assert [e.payload["cases"] for e in fixture.events if e.type == "progress"] == list(
        range(1, 15)
    )
    assert [c.phase for c in fixture.cases] == ["examples"] + ["positive"] * 5 + ["performance"] * 8
    fixture.config.limits.concurrency = 33
    with pytest.raises(ValueError):
        fixture.execute()


def test_dns_failure(fixture, monkeypatch):

    def missing(*args, **kw):
        raise socket.gaierror()

    monkeypatch.setattr(socket, "getaddrinfo", missing)
    assert (
        fixture.execute().status == "error"
        and fixture.events[-1].payload["reason"] == "environment"
    )
    assert not fixture.calls


@pytest.mark.parametrize("env", ["local", "test", "staging", "production"])
@pytest.mark.parametrize("phase", ["negative", "boundary"])
def test_authorized_phase(fixture, monkeypatch, env, phase):
    config = fixture.config
    config.target.env_kind = env
    config.target.allow_private_network = True
    config.target.base_url = str(config.target.base_url).replace("127.0.0.1", "10.1.2.3")
    config.strategies.examples.enabled = config.strategies.positive.enabled = False
    getattr(config.strategies, phase).enabled = True
    config.limits.max_requests_total = 1
    if env == "production":
        config.target.allowed_methods = ["GET"]
        config.limits.rate_limit_rps = 2
        with pytest.raises(ValueError, match="production"):
            fixture.execute()
        assert not fixture.calls
        config.allow_unsafe_production = True
        config.target.allowed_methods = ["POST"]
    connect = socket.socket.connect

    def local(sock, address):
        assert address[0] == "10.1.2.3"
        connect(sock, ("127.0.0.1", address[1]))

    monkeypatch.setattr(socket.socket, "connect", local)
    assert fixture.execute().cases == len(fixture.calls) == 1
    assert fixture.cases[0].phase == phase
    assert fixture.events[0].payload["allow_unsafe_production"] == (env == "production")


def test_plugins(fixture, tmp_path, monkeypatch):
    from api_sentinel.engine.plugins import load_plugins

    path = tmp_path / "local.py"
    path.write_text("""from api_sentinel.engine.plugins import check
@check
def broken(request, response):
    raise RuntimeError("hidden text")
@check
def healthy(request, response):
    return request["method"] == "POST" and response["status"] == 200
""")
    monkeypatch.setenv("API_SENTINEL_PLUGIN", str(path))
    assert load_plugins([]) == ()
    for bad in [
        "https://example.invalid/file.py",
        path.as_uri(),
        "//host/x.py",
        tmp_path / "missing.py",
        tmp_path,
    ]:
        with pytest.raises(ValueError):
            load_plugins([bad])
    other = tmp_path / "other.txt"
    other.write_text(path.read_text())
    alias = tmp_path / "alias.py"
    alias.symlink_to(other)
    with pytest.raises(ValueError):
        load_plugins([alias])
    fixture.config.strategies.positive.enabled = False
    result = fixture.execute(plugins=load_plugins([path]))
    assert result.status == "completed" and result.failures == 1
    assert [(c.name, c.result, c.message) for c in fixture.cases[0].checks[-2:]] == [
        ("plugin.broken", "fail", "Plugin check error"),
        ("plugin.healthy", "pass", ""),
    ]
    assert "hidden text" not in str(fixture.cases)


@pytest.mark.parametrize("status", [401, 403, 200])
def test_auth_probe(fixture, status):
    doc = json.loads(json.dumps(DOC))
    doc["components"] = {
        "securitySchemes": {"access": {"type": "apiKey", "in": "header", "name": "X-Access"}}
    }
    doc["security"] = [{"access": []}]
    fixture.document = lambda _: doc
    fixture.variant = status
    fixture.sessions["access"] = uuid4().hex
    fixture.config.auth = {"kind": "headers", "values": {"X-Access": "session:access"}}
    fixture.config.limits.max_requests_total = 3
    result = fixture.execute()
    assert result.status == "completed" and result.failures == (status == 200)
    assert result.cases == len(fixture.calls) == fixture.events[-1].payload["requests"] == 3
    assert [h.get("X-Access") for _, h, _ in fixture.calls] == [None] + [
        fixture.sessions["access"]
    ] * 2
    assert 0 <= json.loads(fixture.bodies[0]) <= 1000
    check = fixture.cases[0].checks[0]
    assert check.name == "auth_enforcement" and check.result == (
        "fail" if status == 200 else "pass"
    )


def test_dns_connections(fixture, monkeypatch):
    config = fixture.config
    config.target.base_url = str(config.target.base_url).replace("127.0.0.1", "fixture.test")
    answers = []
    connected = []
    connect = socket.socket.connect

    def resolve(host, port, **kwargs):
        assert host == "fixture.test"
        answers.append("127.0.0.2" if fixture.calls else "127.0.0.1")
        return [(0, 0, 0, 0, (answers[-1], port))]

    def observe(sock, address):
        connected.append(address[0])
        return connect(sock, address)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket.socket, "connect", observe)
    assert fixture.execute().cases == len(fixture.calls) == 6
    assert answers == ["127.0.0.1"]
    assert resolve("fixture.test", 80)[0][-1][0] == "127.0.0.2"
    assert connected == ["127.0.0.1"] * 6
    assert all(h["Host"].startswith("fixture.test:") for _, h, _ in fixture.calls)


def test_first_summary(fixture):
    from api_sentinel.security.redact import MASK, redact

    secret = uuid4().hex
    fixture.sessions["auth"] = secret
    fixture.config.auth = {"kind": "bearer", "values": {"token": "session:auth"}}
    fixture.config.target.name = secret

    def observe(row):
        assert redact(secret) == MASK
        assert row.config.target.name == MASK
        assert row.config.auth.values == {"token": "session:auth"}
        fixture.rows.append(row)

    fixture.summary = observe
    assert fixture.execute().status == "completed"
    assert len(fixture.rows) == 2 and secret not in str(fixture.rows)


def test_oauth_denied(fixture):
    fixture.sessions = {k: uuid4().hex for k in ("token", "password", "id")}
    fixture.config.auth = {
        "kind": "oauth2_cc",
        "values": {"client_id": "session:id", "client_secret": "session:password"},
        "token_url": str(fixture.config.target.base_url) + "token",
    }
    with pytest.raises(ValueError, match="OAuth host"):
        fixture.execute()
    assert not fixture.calls


def test_request_bytes(fixture):
    from api_sentinel.security.fetch import exchange

    url = str(fixture.config.target.base_url) + "x?q=1"
    pin = Pins(True).pin(url)
    body = b"abc"
    headers = {"X-Trace": "é"}
    size = len(
        (
            f"POST /x?q=1 HTTP/1.1\r\nHost: 127.0.0.1:{pin.origin[2]}\r\n"
            "Accept-Encoding: identity\r\nContent-Length: 3\r\nX-Trace: é\r\n\r\n"
        ).encode("latin1")
    ) + len(body)
    with pytest.raises(ValueError, match="too large"):
        exchange(pin, url, "POST", headers, body, 1, 100, size - 1)
    assert not fixture.calls
    assert exchange(pin, url, "POST", headers, body, 1, 100, size).status == 200
    assert fixture.bodies == [body]


def test_fetch_size(fixture):
    from api_sentinel.security.fetch import fetch

    with pytest.raises(ValueError, match="5 MiB"):
        fetch(str(fixture.config.target.base_url) + "oversize", Pins(True))
    assert len(fixture.calls) == 1


@pytest.mark.parametrize("download", [False, True])
def test_drip_deadline(fixture, monkeypatch, download):
    from api_sentinel.security import fetch

    fixture.variant = "drip"
    if download:
        assert fetch.FETCH_TIMEOUT == 10
        monkeypatch.setattr(fetch, "FETCH_TIMEOUT", 0.14)
        with pytest.raises(TimeoutError):
            fetch.fetch(str(fixture.config.target.base_url), Pins(True))
    else:
        fixture.config.strategies.positive.enabled = False
        fixture.config.limits.request_timeout_s = 0.14
        assert fixture.execute().failures == 1
        assert fixture.cases[0].checks[0].message == "timeout"
    assert monotonic() - fixture.calls[0][2] < 0.7


def test_example_and_user(fixture):
    fixture.config.strategies.positive.enabled = False
    assert fixture.execute(user_yaml="cases: [{operation: send, body: 17}]").cases == 2
    assert [(c.phase, c.kind, c.request.body) for c in fixture.cases] == [
        ("examples", "positive", 1),
        ("user", "user", 17),
    ]
    assert fixture.bodies == [b"1", b"17"]


def test_stateful_lifecycle(fixture):
    fixture.config.strategies.stateful.enabled = True
    steps = []

    def fail(execution, registry):
        steps.append("stateful")
        raise ValueError

    def reset(execution, registry):
        assert "warning" in fixture.events[-1].payload
        steps.append("reset")

    hooks = {"reset": reset, "stateful": fail, "cleanup": lambda *_: steps.append("cleanup")}
    assert fixture.execute(hooks=hooks).status == "error"
    assert steps == ["reset", "stateful", "cleanup"]


def test_multiple_probes(fixture):
    doc = json.loads(json.dumps(DOC))
    doc["components"] = {"securitySchemes": {"login": {"type": "http", "scheme": "bearer"}}}
    doc["security"] = [{"login": []}]
    for name in ("second", "excluded", "optional"):
        op = json.loads(json.dumps(doc["paths"]["/x"]["post"]))
        op["operationId"] = name
        doc["paths"]["/" + name] = {"post": op}
    doc["paths"]["/optional"]["post"]["security"] = [{}, {"login": []}]
    fixture.document = lambda _: doc
    fixture.config.auth = {"kind": "bearer", "values": {"token": "session:key"}}
    fixture.sessions["key"] = uuid4().hex
    fixture.config.strategies.examples.enabled = fixture.config.strategies.positive.enabled = False
    fixture.config.selection.exclude = ["excluded"]
    fixture.config.checks.enabled = ["auth_enforcement"]
    assert fixture.execute().failures == 2
    assert [path for path, _, _ in fixture.calls] == ["/x", "/second"]
    assert all("Authorization" not in headers for _, headers, _ in fixture.calls)
    assert fixture.events[1].type == "phase_started" and fixture.events[-2].type == "phase_done"


def test_short_credentials_send_nothing(fixture):
    fixture.config.auth = {
        "kind": "basic",
        "values": {"username": "session:user", "password": "session:password"},
    }
    fixture.sessions = {"user": "u", "password": "pw"}
    # The username is an identifier, so the password is the first value refused.
    with pytest.raises(WeakCredential, match="Credential 'password' is shorter than 8"):
        fixture.execute()
    assert fixture.calls == []


def test_minimized_capture_replays(fixture):
    from api_sentinel.cli.execution import Sink, engine_adapter, run_in_process

    fixture.variant = "shrink"
    fixture.config.strategies.examples.enabled = False
    fixture.config.limits.max_examples_per_op = 100
    from api_sentinel.reports.reproduction import build

    events = []
    sink = Sink(fixture.config, shrink_document())
    sink.emit = lambda kind, data: events.append((kind, data))
    report, cases = run_in_process(engine_adapter(), sink)
    failure = next(f for f in report.failures if f.category == "unexpected_server_error")
    first = next(c for c in cases if c.response.status == 500)
    final = next(c for c in cases if c.id == failure.minimized_case_id)
    assert first.id == failure.original_case_id
    assert len(json.dumps(final.request.body)) < len(json.dumps(first.request.body))
    assert final.request.body["trigger"] == ""
    assert [c.request.body for c in cases if c.phase == "replay"] == [final.request.body] * 3
    assert failure.reproducibility == "deterministic"
    assert [c.response.status for c in cases if c.phase == "replay"] == [500] * 3
    event = next(
        data for kind, data in events if kind == "failure" and data["failure_id"] == failure.id
    )
    exported = build(
        failure, first, final, str(fixture.config.target.base_url), fixture.config.auth
    )
    for key, item in (("original_size", first), ("minimized_size", final)):
        value = item.request.body
        expected = {
            "json_bytes": len(json.dumps(value, separators=(",", ":")).encode()),
            "nodes": 3 + len(value["items"]),
            "string_length": 7 * len(value["items"]),
        }
        assert event[key] == getattr(exported, key).model_dump()
        assert event[key]["body"] == expected
    assert all(
        event["original_size"]["total"][k] > event["minimized_size"]["total"][k] for k in expected
    )
    assert event["reproducibility"] == "deterministic"


def shrink_document():
    doc = json.loads(json.dumps(DOC))
    doc["paths"]["/x"]["post"]["requestBody"]["content"]["application/json"] = {
        "schema": {
            "type": "object",
            "required": ["trigger", "items"],
            "additionalProperties": False,
            "properties": {
                "trigger": {"type": "string", "enum": [""]},
                "items": {
                    "type": "array",
                    "maxItems": 20,
                    "items": {"type": "string", "enum": ["payload"]},
                },
            },
        }
    }
    return doc


@pytest.mark.parametrize("limit,stop", [(20, 100), (3, 100), (4, 100), (20, 2), (5, 100)])
def test_resource_lifecycle(limit, stop, tmp_path, monkeypatch):
    from api_sentinel.contracts import RunConfig
    from api_sentinel.contracts.results import CaseRecord
    from api_sentinel.engine.orchestrator import replay_cases

    doc = {"openapi": "3.0.3", "info": {"title": "Lifecycle", "version": "1"}, "paths": {}}
    paths = doc["paths"]
    ids = []
    calls = []

    def operation(method, path, name, status="200"):
        item = paths.setdefault(path, {})
        op = item[method] = {"operationId": name, "responses": {status: {"description": "ok"}}}
        if "{" in path:
            item["parameters"] = [
                {"in": "path", "name": "id", "required": True, "schema": {"type": "integer"}}
            ]
        return op

    operation("post", "/reset", "reset")
    create = operation("post", "/items", "create", "201")
    create["responses"]["201"]["links"] = {
        "remove": {"operationId": "delete", "parameters": {"id": "$response.body#/id"}}
    }
    operation("get", "/items/{id}", "read")["responses"]["410"] = {"description": "gone"}
    operation("delete", "/items/{id}", "delete")
    operation("patch", "/items/{id}", "update")["requestBody"] = {
        "content": {"application/json": {"schema": {"type": "object"}}}
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def handle_request(self):
            calls.append((self.command, self.path))
            status = 200
            if self.path == "/items":
                ids.append(len(calls))
                status = 201
            elif self.command == "DELETE":
                assert self.path == f"/items/{ids[-1]}"
                ids.pop()
            elif self.command == "GET" and limit == 5:
                status = 500
            elif self.command == "GET" and not ids:
                status = 410
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"id": ids[-1] if ids else None, "revision": 0}).encode())

        do_GET = do_POST = do_DELETE = do_PATCH = handle_request

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        sink = Memory(url)
        sink.document = lambda _: doc
        sink.stop = stop
        hits = []
        sink.link = lambda op, label: hits.append(label)
        cfg = sink.config
        cfg.target.allowed_methods = ["POST", "PATCH", "GET", "DELETE"]
        cfg.strategies.examples.enabled = cfg.strategies.positive.enabled = False
        cfg.strategies.stateful.enabled = True
        cfg.strategies.stateful.options = {
            "reset_url": url + "/reset",
            "crud": {
                "create": "create",
                "read": "read",
                "update": "update",
                "delete": "delete",
                "changes": {"revision": 1},
            },
        }
        cfg.limits.max_requests_total = limit
        cfg = RunConfig.model_validate(cfg.model_dump())
        links = "links:\n  - from: POST /items -> 201\n    to: GET /items/{id}\n    map: { path.id: '$response.body#/id' }"
        result = run(cfg, sink, user_yaml=links)
        assert result.status == ("cancelled" if stop == 2 else "completed")
        assert not ids and len(calls) <= limit
        if limit == 3:
            # No room for the delete and its verification, so nothing is created.
            assert calls == [("POST", "/reset")]
            return
        assert calls[:2] == [("POST", "/reset"), ("POST", "/items")]
        if limit == 5:
            assert sink.failures and calls[-2:] == [("DELETE", "/items/2"), ("GET", "/items/2")]
            return
        if stop == 2 or limit == 4:
            assert calls[2:4] == [("DELETE", "/items/2"), ("GET", "/items/2")]
            return
        cleanup = next(e.payload for e in sink.events if e.type == "phase_done")["cleanup"]
        assert cleanup["removed"] == cleanup["deleted"] > 0
        assert cleanup["still_present"] == cleanup["unverified"] == 0
        assert [v for v, _ in calls[1:7]] == ["POST", "GET", "PATCH", "GET", "DELETE", "GET"]
        assert any(label.startswith("user ") for label in hits)
        phase = next(e.payload for e in sink.events if e.type == "phase_done")
        assert phase["stateful_minimization"] == "supported"
        assert phase["cleanup"]["failed"] == 0
        failed = next(
            c for c in sink.cases if any(x.name == "stateful_inconsistency" for x in c.checks)
        )
        sequence = [
            CaseRecord.model_validate_json(c.model_dump_json())
            for c in sink.cases
            if c.sequence_id == failed.sequence_id
        ]
        before = len(calls)
        actual = replay_cases(result.config, sequence, doc)
        assert len(actual) == 6 and not ids
        assert all(path == f"/items/{before + 1}" for _, path in calls[before + 1 :])
        assert any(check.name == "stateful_inconsistency" for check in actual[3].checks)
        assert any(
            a.id == failed.id and b and b.step_index < a.step_index for a, b in sink.failures
        )

        from fastapi.testclient import TestClient

        from api_sentinel.server.app import create_app

        monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "state.db"))
        with TestClient(create_app(), base_url="http://127.0.0.1/api/v1/") as client:
            pid = client.post("projects", json={"name": "Lifecycle"}).json()["id"]
            version = client.post(
                "specs/import",
                json={
                    "project_id": pid,
                    "name": "Fixture",
                    "label": "1",
                    "source_kind": "paste",
                    "source": json.dumps(doc),
                },
            ).json()
            config = result.config.model_dump(mode="json")
            config.update(project_id=pid, spec_version_id=version["id"])
            rid = client.post("runs", json=config).json()["id"]
            assert "event: run_done" in client.get(f"runs/{rid}/events").text
            failure = next(
                f
                for f in client.get(f"runs/{rid}/failures").json()
                if f["category"] == "stateful_inconsistency"
            )
            assert failure["minimization"] == "succeeded"
            before = len(calls)
            response = client.post(f"failures/{failure['id']}/replay")
            assert response.is_success and not ids
            assert any(c["name"] == "stateful_inconsistency" for c in response.json()["checks"])
            # The last read is the replayed delete being verified.
            assert [v for v, _ in calls[before:]] == ["POST", "PATCH", "GET", "DELETE", "GET"]
            assert all(path == f"/items/{before + 1}" for _, path in calls[before + 1 :])


def parameter_document(location):
    """One GET whose failure depends on a single string parameter beside a fixed query flag."""
    name = {"query": "q", "path": "item"}[location]
    text = {"type": "string", "pattern": "^[a-z]+$", "maxLength": 40}
    doc = json.loads(json.dumps(DOC))
    doc["paths"] = {
        ("/x" if location == "query" else "/x/{item}"): {
            "get": {
                "operationId": "read",
                "parameters": [
                    {"in": location, "name": name, "required": True, "schema": text},
                    {
                        "in": "query",
                        "name": "flag",
                        "required": True,
                        "schema": {"type": "string", "enum": ["on"]},
                    },
                ],
                "responses": {"200": {"description": "ok"}},
            }
        }
    }
    return doc


@pytest.mark.parametrize("location", ["query", "path"])
def test_shrink_outside_the_body_is_retained(fixture, location):
    """F-11: an unchanged, absent body must not discard a smaller query or path."""
    fixture.variant = f"shrink-{location}"
    fixture.config.strategies.examples.enabled = False
    fixture.config.strategies.boundary.enabled = False
    fixture.config.strategies.negative.enabled = False
    fixture.config.target.allowed_methods = ["GET"]
    fixture.config.checks.enabled = ["not_a_server_error"]
    fixture.config.limits.max_examples_per_op = 200
    doc = parameter_document(location)
    fixture.document = lambda _: doc
    found = []
    fixture.findings = lambda *observed: found.append(observed)  # Asks the engine to replay.
    assert fixture.execute().failures == 1
    ((first, final, replays),) = found
    assert final, "the smaller request was discarded"
    name = "q" if location == "query" else "item"
    before, after = (getattr(c.request, location)[name] for c in (first, final))
    assert len(after) == 5 < len(before)
    assert first.request.body == final.request.body is None
    assert final.request.query["flag"] == "on"  # The rest of the trigger is retained.
    event = next(e.payload for e in fixture.events if e.type == "failure")
    assert event["minimized_case_id"] == final.id
    original, reduced = event["original_size"], event["minimized_size"]
    assert all(
        original[location][k] > reduced[location][k] for k in ("json_bytes", "string_length")
    )
    assert original["total"]["json_bytes"] > reduced["total"]["json_bytes"]
    assert len(replays) == 3 and {c.phase for c in replays} == {"replay"}
    assert all(getattr(c.request, location)[name] == after for c in replays)
    assert all(c.response.status == 500 for c in replays)


def test_shrinking_never_moves_to_a_different_violation(fixture):
    """F-11: the minimized case must fail the way the original did, not only the same check."""
    # With the fixed seed the first failing input is longer than five characters.
    fixture.variant = "shrink-drift"
    fixture.config.strategies.examples.enabled = False
    fixture.config.strategies.boundary.enabled = False
    fixture.config.strategies.negative.enabled = False
    fixture.config.target.allowed_methods = ["GET"]
    fixture.config.checks.enabled = ["response_schema_conformance"]
    fixture.config.limits.max_examples_per_op = 200
    doc = parameter_document("query")
    number = {"type": "integer"}
    doc["paths"]["/x"]["get"]["responses"]["200"]["content"] = {
        "application/json": {"schema": {"type": "object", "properties": {"a": number, "b": number}}}
    }
    fixture.document = lambda _: doc
    found = []
    fixture.findings = lambda *observed: found.append(observed)
    assert fixture.execute().failures == 1
    ((first, final, replays),) = found
    violated = {c.message for c in first.checks if c.result == "fail"}
    assert violated == {"response_schema_conformance /a (type)"}  # The first failing draw is long.
    assert final, "the smaller request with the same violation was discarded"
    assert {c.message for c in final.checks if c.result == "fail"} == violated
    assert len(final.request.query["q"]) == 5 < len(first.request.query["q"])
    assert len(replays) == 3
