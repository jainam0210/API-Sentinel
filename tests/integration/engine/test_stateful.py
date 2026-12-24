"""Real HTTP sequences: inference, cleanup, fresh identifiers, labels and measurement limits."""

import json
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread
from time import monotonic

import pytest

from api_sentinel.analysis.classify import classify
from api_sentinel.analysis.grouping import failure_record
from api_sentinel.analysis.regression import auxiliary, corpus
from api_sentinel.contracts import RunConfig
from api_sentinel.contracts.config import Limits
from api_sentinel.engine import orchestrator
from api_sentinel.engine.capture import is_step
from api_sentinel.engine.phases.stateful import Link, add_links, removes
from api_sentinel.spec.registry import index
from api_sentinel.spec.validate import load

from .test_run import Memory


def content(schema):
    return {"content": {"application/json": {"schema": schema}}}


ITEM = {
    "type": "object",
    "required": ["id", "name"],
    "properties": {"id": {"type": "integer"}, "name": {"type": "string"}},
}
NEW = {
    "type": "object",
    "required": ["name"],
    "additionalProperties": False,
    # The run recognises rows it created by the text it put in the note.
    "properties": {"name": {"type": "string", "enum": ["a", "b"]}, "note": {"type": "string"}},
}
# No links are declared. The library has to infer them from the schemas.
DOC = {
    "openapi": "3.0.3",
    "info": {"title": "Items", "version": "1"},
    "paths": {
        "/items": {
            # No response schema, so the listing serves as evidence but adds no transitions.
            "get": {"operationId": "list", "responses": {"200": {"description": "all"}}},
            "post": {
                "operationId": "create",
                "requestBody": {"required": True, **content(NEW)},
                "responses": {
                    "201": {"description": "created", **content(ITEM)},
                    "400": {"description": "invalid"},
                },
            },
        },
        "/items/{item_id}": {
            "parameters": [
                {"in": "path", "name": "item_id", "required": True, "schema": {"type": "integer"}}
            ],
            "get": {
                "operationId": "read",
                "responses": {
                    "200": {"description": "ok", **content(ITEM)},
                    "404": {"description": "missing"},
                },
            },
            "delete": {
                "operationId": "remove",
                "responses": {
                    "204": {"description": "gone"},
                    "404": {"description": "missing"},
                },
            },
        },
    },
}


class Items(Memory):
    def __init__(self, root):
        super().__init__(root)
        self.calls = []
        self.items = {}
        self.next = 100
        self.existing = 0
        self.lock = Lock()
        self.links = []
        self.found = []
        self.doc = deepcopy(DOC)
        self.answer = lambda method, key: None
        self.config.target.allowed_methods = ["GET", "POST", "DELETE"]
        for name in ("examples", "positive"):
            getattr(self.config.strategies, name).enabled = False
        self.config.strategies.stateful.enabled = True
        self.config.limits.max_stateful_steps = 4
        # Ownership of the identifier, not input validation, is under test.
        self.config.checks.enabled = ["not_a_server_error"]

    def document(self, _):
        return self.doc

    def link(self, source, label):
        self.links.append(label)

    def findings(self, first, final, replays):
        self.found.append((first, final, replays))

    def label(self, first, replays, name="not_a_server_error"):
        def failed(case):
            return any(c.name == name and c.result == "fail" for c in case.checks)

        return failure_record(
            first, classify(first, name), name, 42, replay_outcomes=[failed(c) for c in replays]
        ).reproducibility

    def done(self, phase):
        return next(
            e.payload for e in self.events if e.type == "phase_done" and e.payload["phase"] == phase
        )


@pytest.fixture
def items():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def handle_request(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            key = self.path.rpartition("/")[2]
            with sink.lock:
                sink.calls.append((self.command, self.path))
                sink.body = body
                status, reply = 404, None
                listing = (self.command, self.path) == ("GET", "/items")
                forced = None if listing else sink.answer(self.command, key)
                if forced == "drop":
                    self.close_connection = True
                    return
                if listing:
                    status, reply = 200, {"items": list(sink.items.values())}
                elif forced:
                    status = forced
                elif self.command == "POST" and sink.existing:
                    status, reply = sink.existing, sink.items["7"]
                elif self.command == "POST":
                    try:
                        sent = json.loads(body)
                        name, note = sent["name"], sent.get("note", "")
                        if not isinstance(note, str):
                            raise TypeError
                    except (ValueError, KeyError, TypeError):
                        status = 400
                    else:
                        sink.next += 1
                        reply = {"id": sink.next, "name": name, "note": note}
                        sink.items[str(sink.next)] = reply
                        status = 201
                elif key in sink.items:
                    if self.command == "DELETE":
                        del sink.items[key]
                        status = 204
                    else:
                        status, reply = 200, sink.items[key]
            self.send_response(status)
            if status != 204:
                data = json.dumps(reply).encode()
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if status != 204:
                self.wfile.write(data)

        do_GET = do_POST = do_DELETE = handle_request

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        sink = Items(f"http://127.0.0.1:{server.server_port}")
        yield sink
        server.shutdown()
        thread.join()


def test_inferred_links_clean_up(items):
    items.items["7"] = {"id": 7, "name": "existing"}
    items.config.limits.max_examples_per_op = 20
    assert items.execute().status == "completed"
    linked = [c for c in items.cases if c.operation_id != "create" and c.step_index]
    created = {c.response.body["id"] for c in items.cases if c.response.status == 201}
    # The identifier flows from the create response without any declared link.
    assert any(c.request.path["item_id"] in created for c in linked)
    assert items.links and all(label.startswith("inferred ") for label in items.links)
    assert items.items == {"7": {"id": 7, "name": "existing"}}
    stats = items.done("stateful")["cleanup"]
    assert stats["created"] == stats["deleted"] == len(created) > 0
    assert stats["failed"] == stats["unidentified"] == stats["unconfirmed"] == 0
    assert stats["teardown"] > 0
    warning = next(e for e in items.events if e.payload.get("phase") == "stateful")
    assert warning.type == "phase_started" and "modify" in warning.payload["warning"]


@pytest.mark.parametrize("status", [200, 201])
def test_existing_resource_is_never_deleted(items, status):
    """The create returns a row that was there before the run, as an upsert would."""
    responses = items.doc["paths"]["/items"]["post"]["responses"]
    responses[str(status)] = responses["201"]
    items.items["7"] = {"id": 7, "name": "existing"}
    items.existing = status
    items.config.limits.max_examples_per_op = 30
    assert items.execute().status == "completed"
    assert any(c.response.status == status for c in items.cases if c.operation_id == "create")
    assert not [call for call in items.calls if call[0] == "DELETE"]
    assert "7" in items.items
    stats = items.done("stateful")["cleanup"]
    # Both the generated delete steps and teardown were refused.
    assert stats["unconfirmed"] > 0 and stats["refused"] > 0 and stats["created"] == 0


def test_inferred_cleanup_without_listing_reports_leftovers(items):
    items.config.selection.exclude = ["list"]
    assert items.execute().status == "completed"
    assert not [call for call in items.calls if call[0] == "DELETE"]
    assert items.done("stateful")["cleanup"]["unconfirmed"] == len(items.items) > 0


@pytest.mark.parametrize("declared", [False, True])
def test_stopped_stored_replay_cleans_up(items, declared):
    if declared:
        items.config.strategies.stateful.options["links"] = [
            {
                "from": "POST /items -> 201",
                "to": f"{method} /items/{{item_id}}",
                "map": {"path.item_id": "$response.body#/id"},
            }
            for method in ("GET", "DELETE")
        ]
    row = items.execute()
    ids = {c.sequence_id for c in items.cases if c.operation_id == "read"} - {None}
    sequence = next(
        rows
        for key in ids
        if (rows := [c for c in items.cases if c.sequence_id == key and is_step(c)])[
            0
        ].response.status
        == 201
    )
    # Drop the recorded delete so that only teardown can remove the resource.
    sequence = [c for c in sequence if c.operation_id != "remove"]
    created = stopped = 0
    for total in range(1, 14):
        config = row.config.model_copy(deep=True)
        config.limits.max_requests_total = total
        before, start = items.next, len(items.calls)
        try:
            orchestrator.replay_cases(config, sequence, items.doc)
        except orchestrator.ReplayLimit:
            stopped += items.next > before
        created += items.next > before
        assert not items.items and len(items.calls) - start <= total
    assert created > stopped > 0


@pytest.mark.parametrize("attempts", [0, 1, 2])
@pytest.mark.parametrize("cause", ["budget", "drop"])
def test_incomplete_reproduction_supports_no_label(items, attempts, cause):
    items.config.strategies.stateful.enabled = False
    items.config.strategies.boundary.enabled = True
    items.config.selection.operation_ids = ["read"]
    items.config.limits.max_examples_per_op = 1
    if cause == "budget":
        items.config.limits.max_requests_total = 1 + attempts
    items.answer = lambda method, key: (
        "drop" if cause == "drop" and len(items.calls) > 1 + attempts else 500
    )
    items.execute()
    first, _, replays = next(row for row in items.found if row[0].phase == "boundary")
    assert first.response.status == 500 and replays == []
    assert len([c for c in items.cases if c.phase == "replay" and c.response]) == attempts
    assert items.done("boundary")["reproduction"] == {"complete": 0, "incomplete": 1}


def test_replay_sequence_rejects_unknown_or_partial(items):
    row = items.execute()
    sequence = next(c.sequence_id for c in items.cases if c.step_index == 1)
    partial = [c for c in items.cases if c.sequence_id != sequence or c.step_index]
    before = len(items.calls)
    for cases, key in ((items.cases, "missing"), (partial, sequence)):
        with pytest.raises(ValueError, match="sequence"):
            orchestrator.replay_sequence(row.config, cases, items.doc, key)
    assert len(items.calls) == before


@pytest.mark.parametrize("inferred", [True, False])
def test_inferred_delete_needs_ownership(inferred):
    doc = deepcopy(DOC)
    doc["paths"]["/orders"] = {"post": {**DOC["paths"]["/items"]["post"], "operationId": "order"}}
    ops = index(doc).operations
    link = Link("order", "201", "x", "remove", inferred, ())
    # An order naming an item did not create that item.
    assert removes(link, ops["order"], ops["remove"]) is not inferred
    assert removes(link, ops["create"], ops["remove"])


@pytest.mark.parametrize("failure", [500, "drop"])
def test_failed_deletes_do_not_strand_others(items, failure):
    def answer(method, key):
        return failure if method == "DELETE" and int(key) % 2 else None

    items.answer = answer
    items.config.selection.operation_ids = ["create", "list", "remove"]
    items.config.limits.max_examples_per_op = 30
    items.config.limits.max_stateful_steps = 8
    row = items.execute()
    assert row.status == "completed" and items.events[-1].payload["reason"] == "finished"
    # Every even identifier is gone, including those created after an undeletable one.
    assert items.items and all(int(key) % 2 for key in items.items)
    owned = {}
    for case in items.cases:
        if case.operation_id == "create" and case.response.status == 201:
            owned.setdefault(case.sequence_id, []).append(case.response.body["id"] % 2)
    assert any(1 in ids and 0 in ids[ids.index(1) :] for ids in owned.values())
    stats = items.done("stateful")["cleanup"]
    assert stats["failed"] == len(items.items)
    assert stats["created"] == stats["failed"] + stats["deleted"]


def test_dropped_connection_ends_only_its_sequence(items):
    items.answer = lambda method, key: "drop" if method == "GET" else None
    items.config.limits.max_examples_per_op = 10
    row = items.execute()
    assert row.status == "completed" and items.events[-1].payload["reason"] == "finished"
    lost = [c for c in items.cases if c.response is None]
    assert lost and all(c.checks[0].name == "environment" for c in lost)
    assert len({c.sequence_id for c in items.cases}) > len({c.sequence_id for c in lost}) > 0
    assert not items.items


@pytest.mark.parametrize("label", ["deterministic", "flaky", "not_reproduced"])
def test_sequence_failure_replays(items, label):
    reads = []

    def answer(method, key):
        # A read that verifies a delete finds nothing and does not advance the alternation.
        if method != "GET" or key not in items.items:
            return None
        replaying = bool(items.cases) and items.cases[-1].phase == "replay"
        if not replaying:
            return 500
        reads.append(key)
        fail = label == "deterministic" or (label == "flaky" and len(reads) % 2)
        return 500 if fail else None

    items.answer = answer
    assert items.execute().status == "completed"
    linked = [row for row in items.found if row[0].step_index]
    assert linked
    first, final, replays = linked[0]
    assert final is None and len(replays) == 3
    assert items.label(first, replays) == label
    used = {c.request.path["item_id"] for c in [first, *replays]}
    assert len(used) == 4, "each attempt must use the identifier it created"
    assert len({c.sequence_id for c in [first, *replays]}) == 4
    assert not items.items
    assert items.done("stateful")["stateful_minimization"] == "not achieved"


def test_stored_inferred_sequence_uses_fresh_ids(items):
    items.answer = lambda method, key: 500 if method == "GET" else None
    row = items.execute()
    failed = next(first for first, _, _ in items.found if first.step_index)
    sequence = [c for c in items.cases if c.sequence_id == failed.sequence_id and is_step(c)]
    before = items.next
    actual = orchestrator.replay_sequence(row.config, items.cases, items.doc, failed.sequence_id)
    assert [c.operation_id for c in actual] == [c.operation_id for c in sequence]
    again = actual[failed.step_index]
    assert again.response.status == 500 and again.request.path["item_id"] > before
    assert not items.items


@pytest.mark.parametrize("label", ["deterministic", "flaky", "not_reproduced"])
def test_unshrunk_case_replays(items, label):
    items.config.strategies.stateful.enabled = False
    items.config.strategies.boundary.enabled = True
    items.config.selection.operation_ids = ["read"]
    items.config.limits.max_examples_per_op = 1
    replies = {
        "deterministic": [500] * 4,
        "flaky": [500, None, 500, None],
        "not_reproduced": [500, None, None, None],
    }[label]
    items.answer = lambda method, key: replies.pop(0)
    items.execute()
    ((first, final, replays),) = items.found
    assert final is None and len(replays) == 3 and not replies
    assert {c.request.path["item_id"] for c in replays} == {first.request.path["item_id"]}
    assert items.label(first, replays) == label


def test_budget_stop_survives_hypothesis(items):
    """A stop inside a repeated prefix used to surface as an internal generation error."""
    items.config.limits.max_examples_per_op = 100
    for total in range(20, 80, 4):
        items.config.limits.max_requests_total = total
        items.calls.clear()
        items.events.clear()
        row = items.execute()
        assert (row.status, items.events[-1].payload["reason"]) == ("completed", "requests")
        assert len(items.calls) <= total and not items.items
        done = items.done("stateful")
        assert done["stopped"] == "requests" and done["cleanup"]["failed"] == 0


def test_masked_budget_stop_is_restored(items, monkeypatch):
    """Force the substitution, which otherwise depends on the generated prefix."""
    from hypothesis.errors import FlakyStrategyDefinition
    from schemathesis.generation.stateful.state_machine import APIStateMachine

    from api_sentinel.engine.budget import StopRun

    original = APIStateMachine.run.__func__

    def mask(cls, *, settings):
        try:
            original(cls, settings=settings)
        except StopRun:
            raise FlakyStrategyDefinition("diverged") from None

    monkeypatch.setattr(APIStateMachine, "run", classmethod(mask))
    items.config.limits.max_examples_per_op = 100
    items.config.limits.max_requests_total = 30
    assert items.execute().status == "completed"
    assert items.events[-1].payload["reason"] == "requests"
    assert not items.items


def test_generation_divergence_continues(items, monkeypatch):
    from hypothesis.errors import FlakyStrategyDefinition
    from schemathesis.generation.stateful.state_machine import APIStateMachine

    original = APIStateMachine.run.__func__
    limits = []

    def diverge(cls, *, settings):
        limits.append(settings.max_examples)
        if len(limits) == 1:
            raise FlakyStrategyDefinition("diverged")
        original(cls, settings=settings)

    monkeypatch.setattr(APIStateMachine, "run", classmethod(diverge))
    assert items.execute().status == "completed"
    assert limits == [5, 5] and items.done("stateful")["restarts"] == 1
    assert any(c.step_index for c in items.cases)


def test_repeated_failures_share_one_measurement(items):
    items.answer = lambda method, key: 500 if method == "GET" else None
    items.config.limits.max_examples_per_op = 20
    items.execute()
    linked = [row for row in items.found if row[0].step_index and row[0].operation_id == "read"]
    assert len(linked) > 3
    contexts = {
        next(
            c.operation_id
            for c in items.cases
            if c.sequence_id == first.sequence_id and c.step_index == first.step_index - 1
        )
        for first, _, _ in linked
    }
    measured = {replays[0].id for _, _, replays in linked}
    assert len(measured) == len(contexts) < len(linked)


def test_no_links_is_reported(items):
    items.config.selection.operation_ids = ["read"]
    assert items.execute().status == "completed"
    assert not items.calls
    assert items.done("stateful")["skipped_reason"] == "No linked operations selected"


@pytest.mark.parametrize("phase", ["stateful", "performance"])
def test_production_disables_phase(items, phase):
    items.config.strategies.stateful.enabled = False
    getattr(items.config.strategies, phase).enabled = True
    items.config.target.allowed_methods = ["GET"]
    items.config.limits.rate_limit_rps = 2
    RunConfig.model_validate(items.config)
    items.config.target.env_kind = "production"
    with pytest.raises(ValueError, match="Unsafe production"):
        items.execute()
    assert not items.calls


def test_user_link_maps():
    doc = deepcopy(DOC)
    for route in doc["paths"].values():
        for op in route.values():
            if isinstance(op, dict):
                op.pop("operationId")
    shared = doc["paths"]["/items"]["post"]["responses"].pop("201")
    doc["components"] = {"responses": {"Made": shared}}
    doc["paths"]["/items"]["post"]["responses"]["201"] = {"$ref": "#/components/responses/Made"}
    doc = load(json.dumps(doc).encode(), stored=True)
    config = Memory("http://127.0.0.1").config
    row = {
        "from": "POST /items -> 201",
        "to": "GET /items/{item_id}",
        "map": {"path.item_id": "$response.body#/id"},
    }
    config.strategies.stateful.options["links"] = [row]
    add_links(doc, config)
    link = doc["paths"]["/items"]["post"]["responses"]["201"]["links"]["sentinel_user_0"]
    assert link["operationRef"] == "#/paths/~1items~1{item_id}/get"
    assert "links" not in doc["components"]["responses"]["Made"]
    for change in (
        {"to": "GET /unknown"},
        {"from": "POST /items -> 299"},
        {"from": "POST /items"},
        {"map": {}},
        {"map": {"path.item_id": "$request.body#/id"}},
        {"map": {"header.Host": "$response.body#/id"}},
        {"extra": 1},
    ):
        config.strategies.stateful.options["links"] = [row | change]
        with pytest.raises(ValueError):
            add_links(deepcopy(doc), config)


def measured(items, **limits):
    items.config.strategies.stateful.enabled = False
    items.config.strategies.performance.enabled = True
    for name, value in limits.items():
        setattr(items.config.limits, name, value)


def test_performance_duration_and_rate(items):
    measured(items, max_run_seconds=2, concurrency=4, rate_limit_rps=40, max_requests_total=5000)
    start = monotonic()
    assert items.execute().status == "completed"
    assert 1.5 < monotonic() - start < 3.5
    assert items.events[-1].payload["reason"] == "time"
    # Writes are allowed on this target, but measurement keeps to safe methods.
    assert {method for method, _ in items.calls} == {"GET"}
    done = items.done("performance")
    assert done["label"] == "controlled measurement, not a load test"
    assert done["requests"] == len(items.calls) == len(items.cases)
    assert 0 < done["requests_per_second"] <= 40 * 1.1
    assert done["concurrency"] == 4 and done["rate_limit_rps"] == 40


def test_performance_ceilings():
    Limits(rate_limit_rps=200, concurrency=32, max_run_seconds=7200)
    for field, value in (("rate_limit_rps", 201), ("concurrency", 33), ("max_run_seconds", 7201)):
        with pytest.raises(ValueError):
            Limits(**{field: value})


@pytest.mark.parametrize("label", ["flaky", "not_reproduced"])
def test_minimized_labels_through_real_sink(items, label, monkeypatch):
    from api_sentinel.cli.execution import Sink, engine_adapter, run_in_process

    from .test_run import shrink_document

    measured(items)
    items.config.strategies.performance.enabled = False
    items.config.strategies.positive.enabled = True
    items.config.limits.max_examples_per_op = 100
    items.config.target.allowed_methods = ["POST"]
    replies = []
    reproduce = orchestrator.Execution.reproduce

    def start(self, record):
        replies.extend([500, 200, 500] if label == "flaky" else [200, 200, 200])
        return reproduce(self, record)

    monkeypatch.setattr(orchestrator.Execution, "reproduce", start)

    def answer(method, key):
        if replies:
            return replies.pop(0)
        return 500 if len(json.loads(items.body)["items"]) >= 6 else 200

    items.answer = answer
    report, cases = run_in_process(engine_adapter(), Sink(items.config, shrink_document()))
    failure = next(f for f in report.failures if f.category == "unexpected_server_error")
    assert failure.minimization == "succeeded" and failure.reproducibility == label
    assert len([c for c in cases if c.phase == "replay"]) == 3


def test_a_mixed_corpus_replays_each_sequence_with_its_own_resources(items):
    """R-08: ownership reads and finish order used to split a sequence into orphan steps."""
    items.config.strategies.positive.enabled = True
    items.config.limits.max_examples_per_op = 6
    items.config.limits.max_requests_total = 2000
    row = items.execute()
    assert any(auxiliary(case) for case in items.cases)
    # A worker can finish steps of several sequences in any order.
    shuffled = sorted(items.cases, key=lambda case: case.id)
    selected = corpus(shuffled, 42, corpus_per_op=100, include_sequences=True)
    assert not any(auxiliary(case) for case in selected)
    chains = {case.sequence_id for case in selected if case.sequence_id}
    chained = [case for case in selected if case.sequence_id]
    created = {str(c.response.body["id"]) for c in items.cases if c.response.status == 201}
    before = len(items.calls)
    replayed = orchestrator.replay_cases(row.config, selected, items.doc)
    assert [(c.operation_id, c.sequence_id) for c in replayed] == [
        (c.operation_id, c.sequence_id) for c in selected
    ]
    assert len(chains) > 1 and len(chained) > len(chains)
    # Steps after a create use the new identifier, and the replayed chains clean up.
    fresh = {str(c.response.body["id"]) for c in replayed if c.response.status == 201}
    assert fresh and not fresh & created
    steps = [c for c in replayed if c.sequence_id and c.step_index and c.request.path]
    made = {c.sequence_id for c in replayed if c.sequence_id and c.response.status == 201}
    assert steps and all(
        str(c.request.path["item_id"]) not in created for c in steps if c.sequence_id in made
    )
    chained_ids = {
        str(c.response.body["id"]) for c in replayed if c.sequence_id and c.response.status == 201
    }
    assert not chained_ids & items.items.keys()
    assert len(items.calls) > before
