"""Step 8 R-08, R-13, R-18 and R-19: a replay repeats the recorded steps, bytes and violation."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import groupby
from threading import Thread

import pytest

from api_sentinel.cli import execution
from api_sentinel.contracts.results import CaseRecord, RequestRecord
from api_sentinel.engine import orchestrator
from api_sentinel.engine.capture import is_step, request_size, shrunk
from api_sentinel.reports.reproduction import payload
from api_sentinel.store.capture import safe_case

from . import test_stateful
from .scripted import serve
from .test_stateful import Items

items = test_stateful.items


def recorded(sink: Items):
    sink.config.limits.max_examples_per_op = 13
    row = sink.execute()
    assert row.status == "completed"
    return row.config


@pytest.mark.parametrize("position", ["interleaved", "shuffled"])
def test_a_mixed_corpus_replays_each_sequence_once(items, position):
    """Ownership reads come between the steps in the order the requests were sent."""
    config = recorded(items)
    selected = list(items.cases)
    if position == "shuffled":
        selected = selected[1::2] + selected[::2]
    sequences = {c.sequence_id for c in selected if is_step(c)}
    blocks = [
        key for key, _ in groupby(selected, key=lambda c: is_step(c) and c.sequence_id) if key
    ]
    assert len(blocks) > len(sequences) > 5, "the corpus must split sequences"
    config.limits.max_requests_total = 1000
    start, newest = len(items.calls), items.next
    results = execution.replay_cases(execution.engine_adapter(), config, selected, items.doc)
    # Each result answers the case in the same position.
    assert [(r.operation_id, r.sequence_id, r.step_index) for r in results] == [
        (c.operation_id, c.sequence_id if is_step(c) else None, c.step_index) for c in selected
    ]
    old = {c.response.body["id"] for c in selected if c.response.status == 201}
    calls = items.calls[start:]
    assert not [p for m, p in calls if m == "DELETE" and int(p.rpartition("/")[2]) <= newest]
    created = [r.response.body["id"] for r in results if r.response.status == 201]
    assert len(created) == len(old) and min(created) > newest
    reads = [r for r in results if r.sequence_id and r.operation_id == "read" and r.step_index]
    assert any(r.request.path["item_id"] in created for r in reads)
    assert not items.items, "every sequence cleans up once"


def test_ownership_reads_name_their_sequence_but_are_not_steps(items):
    config = recorded(items)
    reads = [c for c in items.cases if c.sequence_id and c.step_index is None]
    assert reads and {c.operation_id for c in reads} == {"list"}
    assert not [c for c in items.cases if c.phase == "stateful" and c.sequence_id is None]
    config.limits.max_requests_total = 1000
    sequence = reads[0].sequence_id
    steps = [c for c in items.cases if c.sequence_id == sequence and c.step_index is not None]
    assert steps, "the sequence has steps of its own"
    # The stored rows of a sequence include its reads. Only its steps are repeated.
    repeated = execution.replay_sequence(
        execution.engine_adapter(), config, items.cases, items.doc, sequence
    )
    assert [r.step_index for r in repeated] == list(range(len(steps)))
    # A read stands alone wherever one is replayed or exported by itself.
    assert exported(reads[0]) is None
    [alone] = execution.replay_cases(execution.engine_adapter(), config, [reads[0]], items.doc)
    assert alone.response.status == 200


def test_a_stopped_corpus_replay_returns_an_exact_prefix(items):
    config = recorded(items)
    selected = list(items.cases)
    lengths = set()
    for total in (3, 8, 15, 25):
        limited = config.model_copy(deep=True)
        limited.limits.max_requests_total = total
        with pytest.raises(orchestrator.ReplayLimit) as stop:
            orchestrator.replay_cases(limited, selected, items.doc)
        done = stop.value.completed
        lengths.add(len(done))
        assert [(r.operation_id, r.sequence_id, r.step_index) for r in done] == [
            (c.operation_id, c.sequence_id if is_step(c) else None, c.step_index)
            for c in selected[: len(done)]
        ]
        assert not items.items
    assert len(lengths) > 1


@pytest.mark.parametrize("then", ["verified", "refused"])
def test_a_verification_read_keeps_its_step_number(items, then):
    """The replay may read back a delete that the recorded run could not, or the reverse."""
    declare(items)
    config = recorded(items)
    sequence = next(rows for rows in sequences_of(items) if deletes_midway(rows))
    cut = next(i for i, c in enumerate(sequence) if c.operation_id == "remove")
    # The recorded run made no verification read after this delete.
    kept = [*sequence[: cut + 1], *sequence[:1]]
    stored = [c.model_copy(update={"step_index": i}) for i, c in enumerate(kept)]
    if then == "refused":
        # The recorded run read the row back, and this time the delete is refused.
        stored = [c.model_copy(update={"step_index": i}) for i, c in enumerate(sequence)]
        items.answer = lambda method, key: 500 if method == "DELETE" else None
    result = orchestrator.replay_cases(config, stored, items.doc)
    assert [r.step_index for r in result] == list(range(len(stored)))
    assert [r.operation_id for r in result] == [c.operation_id for c in stored]
    # A delete that ends the input without a stored verification read stays in range.
    items.answer = lambda method, key: None
    last = orchestrator.replay_cases(config, stored[: cut + 1], items.doc)
    assert [r.operation_id for r in last] == [c.operation_id for c in stored[: cut + 1]]


def sequences_of(sink):
    keys = dict.fromkeys(c.sequence_id for c in sink.cases if c.sequence_id)
    return [[c for c in sink.cases if c.sequence_id == key] for key in keys]


def deletes_midway(rows):
    names = [c.operation_id for c in rows]
    return names[0] == "create" and "remove" in names[1:-1]


def declare(sink):
    sink.config.strategies.stateful.options["links"] = [
        {
            "from": "POST /items -> 201",
            "to": f"{method} /items/{{item_id}}",
            "map": {"path.item_id": "$response.body#/id"},
        }
        for method in ("GET", "DELETE")
    ]


BODY_DOC = {
    "openapi": "3.0.3",
    "info": {"title": "Bodies", "version": "1"},
    "paths": {
        "/x": {
            "post": {
                "operationId": "send",
                "requestBody": {
                    "content": {
                        "application/json": {"schema": {"nullable": True}},
                        "text/plain": {"schema": {"type": "string"}},
                    }
                },
                "responses": {"200": {"description": "ok"}},
            }
        }
    },
}
ABSENT = object()


@pytest.fixture
def bodies():
    """Records the exact bytes and content type of each request."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            seen.append((raw, self.headers.get("Content-Type")))
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        sink = Items(f"http://127.0.0.1:{server.server_port}")
        sink.doc = BODY_DOC
        sink.config.strategies.stateful.enabled = False
        yield sink, seen
        server.shutdown()


@pytest.mark.parametrize(
    ("body", "media", "wire"),
    [
        (ABSENT, None, b""),
        ("null", "application/json", b"null"),
        ('"word"', "application/json", b'"word"'),
        ('"5"', "application/json", b'"5"'),
        ("0", "application/json", b"0"),
        ("'true'", "text/plain", b"true"),
        ("'1.50'", "text/plain", b"1.50"),
        ("'\"quoted\"'", "text/plain", b'"quoted"'),
        ("plain", "text/plain", b"plain"),
    ],
)
def test_replay_and_exports_send_the_recorded_bytes(bodies, body, media, wire):
    sink, seen = bodies
    row = "  - operation: send\n"
    if body is not ABSENT:
        row += f"    media_type: {media}\n    body: {body}\n"
    assert sink.execute(user_yaml="cases:\n" + row).status == "completed"
    assert [raw for raw, _ in seen] == [wire]
    # Through storage: the record is redacted, dumped, and loaded with every field present.
    stored = CaseRecord.model_validate_json(safe_case(sink.cases[0]).model_dump_json())
    seen.clear()
    (again,) = orchestrator.replay_cases(sink.config, [stored], BODY_DOC)
    assert seen == [(wire, media)]
    assert (
        request_size(stored.request).body.json_bytes == request_size(again.request).body.json_bytes
    )
    assert exported(stored) == (wire.decode() if wire else None)


def exported(case):
    from tests.unit.reports.test_exports import example

    item = example()
    item.case = case
    return payload(item)["body"]


def test_adding_a_body_is_never_a_reduction():
    def request(**fields):
        return RequestRecord(method="POST", path_template="/x", **fields)

    absent = request()
    stored = request(body=None, body_size="unavailable")
    number = request(body=0, content_type="application/json")
    null = request(body=None, content_type="application/json")
    for none in (absent, stored):
        assert not shrunk(none, number) and shrunk(number, none)
        assert not shrunk(none, null) and shrunk(null, none)
    assert shrunk(null, number)


FIELDS_DOC = {
    "openapi": "3.0.3",
    "info": {"title": "Fields", "version": "1"},
    "paths": {
        "/x": {
            "get": {
                "operationId": "get",
                "responses": {
                    "200": {
                        "description": "ok",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {n: {"type": "integer"} for n in "ab"},
                                }
                            }
                        },
                    }
                },
            }
        }
    },
}
SCHEMA = "response_schema_conformance"


def observation(name, *failures, status=200):
    from tests.fixtures.mock_data import case

    checks = [{"name": n, "result": "fail", "message": m} for n, m in failures]
    data = case.model_dump(mode="json") | {"id": name, "run_id": "run", "operation_id": "get"}
    data["response"]["status"] = status
    return CaseRecord.model_validate(data | {"checks": checks, "phase": "positive"})


@pytest.mark.parametrize(
    ("replays", "label"),
    [
        ([("/a", 200)] * 3, "deterministic"),
        ([("/b", 200)] * 3, "not_reproduced"),
        ([("/a", 200), ("/b", 200), ("/a", 200)], "flaky"),
        ([("/a", 404)] * 3, "not_reproduced"),
        ([], "not_attempted"),
    ],
    ids=["same", "other-field", "mixed", "other-status-class", "none"],
)
def test_a_replay_confirms_only_the_same_violation(replays, label):
    sink = sink_for()
    original = observation("first", (SCHEMA, f"{SCHEMA} /a"))
    again = [
        observation(f"r{i}", (SCHEMA, f"{SCHEMA} {path}"), status=status)
        for i, (path, status) in enumerate(replays)
    ]
    execution.Capture(sink).findings(original, None, again)
    assert [f.reproducibility for f in sink.failures] == [label]


def test_each_check_of_a_shrunk_case_is_matched_on_its_own():
    """The shrunk case keeps the server error and breaks the schema somewhere else."""
    sink = sink_for()
    server = ("not_a_server_error", "not_a_server_error")
    original = observation("first", server, (SCHEMA, f"{SCHEMA} /a"), status=500)
    smaller = observation("small", server, (SCHEMA, f"{SCHEMA} /b"), status=500)
    execution.Capture(sink).findings(original, smaller, [smaller] * 3)
    found = {f.check_name: (f.minimized_case_id, f.reproducibility) for f in sink.failures}
    assert found == {
        "not_a_server_error": ("small", "deterministic"),
        SCHEMA: (None, "not_attempted"),
    }


def sink_for():
    from tests.fixtures.mock_data import config

    return execution.Sink(config.model_copy(update={"spec_version_id": "v"}), FIELDS_DOC, "run")


@pytest.mark.parametrize(("broken", "code"), [("a", 1), ("b", 0), ("", 0)])
def test_the_replay_command_fails_only_for_the_recorded_violation(
    tmp_path, monkeypatch, broken, code
):
    from typer.testing import CliRunner

    from api_sentinel.cli import main
    from tests.unit.reports.test_exports import example

    monkeypatch.chdir(tmp_path)
    item = example()
    item.case = observation("first")
    item.case.request = RequestRecord(method="GET", path_template="/x")
    item.failure.check_name = SCHEMA
    item.specification = FIELDS_DOC
    replies = [{"a": "text"}, {broken: "text"} if broken else {}]
    with serve(lambda *_: (200, replies.pop(0))) as (url, _):
        item.base_url = url
        config = main.config_for({}, base_url=url)
        # Record the failure as the engine describes it.
        [item.case] = execution.replay_cases(
            execution.engine_adapter(), config, [item.case], FIELDS_DOC
        )
        (tmp_path / "failure.json").write_text(item.model_dump_json())
        result = CliRunner().invoke(main.app, ["replay", "failure.json"])
    assert result.exit_code == code, result.exception
    assert ("did not recur" in result.stderr) == (broken == "b")
