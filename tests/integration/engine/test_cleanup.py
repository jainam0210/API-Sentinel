"""Decision 3 and cleanup verification: an accepted delete is read back before it counts."""

import json
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from typer.testing import CliRunner

from api_sentinel.cli import main
from api_sentinel.cli.output import read_report
from api_sentinel.engine import orchestrator
from api_sentinel.engine.capture import is_step
from api_sentinel.engine.orchestrator import replay_cases
from api_sentinel.engine.phases.stateful import STILL_PRESENT

from . import test_stateful

DOC = test_stateful.DOC
items = test_stateful.items
COUNTS = ("removed", "still_present", "unverified")


def keep_on_delete(sink):
    """Answer every delete with 204 and keep the row, as a broken soft delete does."""
    sink.answer = lambda method, key: 204 if method == "DELETE" else None


def outcomes(stats):
    assert stats["deleted"] == sum(stats[name] for name in COUNTS) > 0
    return {name for name in COUNTS if stats[name]}


def absent_after_delete(case):
    return any(c.message == STILL_PRESENT and c.result == "fail" for c in case.checks)


def test_accepted_delete_is_confirmed_by_reading_it_back(items):
    items.config.limits.max_examples_per_op = 10
    assert items.execute().status == "completed"
    assert outcomes(items.done("stateful")["cleanup"]) == {"removed"}
    assert not items.found and not any(map(absent_after_delete, items.cases))
    created = [c.response.body["id"] for c in items.cases if c.response.status == 201]
    assert created
    for key in created:
        # The first delete of an owned row is the one that removes it. A read must follow it.
        index = items.calls.index(("DELETE", f"/items/{key}"))
        assert ("GET", f"/items/{key}") in items.calls[index + 1 :], "delete without a read back"


def test_row_left_behind_is_a_stateful_inconsistency(items):
    keep_on_delete(items)
    items.config.limits.max_examples_per_op = 10
    row = items.execute()
    stats = items.done("stateful")["cleanup"]
    assert outcomes(stats) == {"still_present"} and items.items
    # Teardown deletes are the only deletes some sequences make, and they are reported too.
    assert stats["teardown"] > 0
    first, _, replays = next(row for row in items.found if absent_after_delete(row[0]))
    assert first.operation_id == "read" and first.response.status == 200
    assert len(replays) == 3 and all(map(absent_after_delete, replays))
    assert items.label(first, replays, "stateful_inconsistency") == "deterministic"

    stored = [c for c in items.cases if c.sequence_id == first.sequence_id and is_step(c)]
    again = orchestrator.replay_sequence(row.config, items.cases, items.doc, first.sequence_id)
    assert [c.operation_id for c in again] == [c.operation_id for c in stored]
    assert absent_after_delete(again[first.step_index])


@pytest.mark.parametrize("why", ["no_read", "error"])
def test_removal_that_cannot_be_read_back_is_not_verified(items, why):
    if why == "no_read":
        items.config.selection.exclude = ["read"]
    else:
        items.answer = lambda method, key: (
            500 if method == "GET" and key not in items.items else None
        )
    items.config.limits.max_examples_per_op = 10
    assert items.execute().status == "completed"
    assert outcomes(items.done("stateful")["cleanup"]) == {"unverified"}
    assert not any(map(absent_after_delete, items.cases))


def lifecycle_document():
    links = {
        name: {"operationId": name, "parameters": {"item_id": "$response.body#/id"}}
        for name in ("read", "change", "remove")
    }
    document = json.loads(json.dumps(DOC))
    document["paths"]["/items"]["post"]["responses"]["201"]["links"] = links
    document["paths"]["/items/{item_id}"]["patch"] = {
        "operationId": "change",
        "requestBody": {"content": {"application/json": {"schema": {"type": "object"}}}},
        "responses": {"200": {"description": "changed"}},
    }
    return document


@pytest.fixture
def lifecycle():
    """A confirmed CRUD resource whose delete can be made to keep the row or to refuse."""
    rows: dict[str, dict] = {}
    state = {"delete": "removes", "next": 0}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def handle_request(self):
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            key = self.path.rpartition("/")[2]
            status, reply = 404, None
            if self.command == "POST":
                state["next"] += 1
                reply = {"id": state["next"], **json.loads(body)}
                rows[str(state["next"])] = reply
                status = 201
            elif key in rows and self.command == "DELETE":
                if state["delete"] == "removes":
                    del rows[key]
                status = 500 if state["delete"] == "refuses" else 204
            elif key in rows:
                if self.command == "PATCH":
                    rows[key].update(json.loads(body))
                status, reply = 200, rows[key]
            data = b"" if status == 204 else json.dumps(reply).encode()
            self.send_response(status)
            if data:
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_PATCH = do_DELETE = handle_request

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        yield f"http://127.0.0.1:{server.server_port}", state
        server.shutdown()
        thread.join()


def cli_run(tmp_path, url, *extra, crud=True):
    (tmp_path / "spec.json").write_text(json.dumps(lifecycle_document()))
    options = (
        "[strategies.stateful.options.crud]\n"
        'create = "create"\nread = "read"\nupdate = "change"\ndelete = "remove"\n'
        'changes = { name = "b" }\nbody = { name = "a" }\n'
    )
    (tmp_path / "config.toml").write_text(
        f'[target]\nbase_url = "{url}"\n'
        'allowed_methods = ["GET", "POST", "PATCH", "DELETE"]\n'
        "[strategies.stateful]\nenabled = true\n"
        + (options if crud else "")
        + '[checks]\nenabled = ["not_a_server_error"]\n'
        "[limits]\nrate_limit_rps = 200\n"
    )
    args = ["test", str(tmp_path / "spec.json"), "--config", str(tmp_path / "config.toml")]
    args += ["--strategies", "stateful", "--report-dir", str(tmp_path / "out"), "--seed", "42"]
    return CliRunner().invoke(main.app, [*args, *extra])


def finished(tmp_path, result):
    assert (tmp_path / "out" / "run.json").exists(), (result.output, result.exception)
    report = read_report(tmp_path / "out" / "run.json")
    phase = next(p for p in report.phases if p.phase == "stateful")
    return report, phase.cleanup


def test_lifecycle_soft_delete_fails_only_the_stateful_policy(tmp_path, monkeypatch, lifecycle):
    monkeypatch.chdir(tmp_path)
    url, state = lifecycle
    state["delete"] = "keeps"
    result = cli_run(tmp_path, url)
    assert result.exit_code == 1, (result.output, result.exception)
    report, cleanup = finished(tmp_path, result)
    assert {f.category for f in report.failures} == {"stateful_inconsistency"}
    # The counts include the deletes made by the three reproduction replays.
    assert cleanup["still_present"] == cleanup["deleted"] == 4 and not cleanup["removed"]
    (failure,) = report.failures
    # The verification read is not a shrink candidate, so no minimization was attempted.
    assert (failure.minimization, failure.reproducibility) == ("not_attempted", "deterministic")
    # The failure carries the time its original request was sent, as recorded on the case.
    corpus = json.loads((tmp_path / "out" / "run.corpus.json").read_text())["cases"]
    sent = {c["id"]: datetime.fromisoformat(c["timestamp"]) for c in corpus}
    assert failure.timestamp == sent[failure.original_case_id]
    assert all(report.run.started_at <= t <= report.run.finished_at for t in sent.values())

    others = "server-error,contract,regression,perf,invariant"
    assert cli_run(tmp_path, url, "--fail-on", others).exit_code == 0
    assert cli_run(tmp_path, url, "--fail-on", "stateful").exit_code == 1


def test_lifecycle_reads_after_a_refused_delete(tmp_path, monkeypatch, lifecycle):
    monkeypatch.chdir(tmp_path)
    url, state = lifecycle
    state["delete"] = "refuses"
    result = cli_run(tmp_path, url)
    report, cleanup = finished(tmp_path, result)
    assert cleanup["deleted"] == 0 and cleanup["failed"] > 0
    found = {(f.check_name, f.operation_id) for f in report.failures}
    assert ("stateful_inconsistency", "read") in found
    assert ("not_a_server_error", "remove") in found


def test_invariant_violation_alone_fails_only_the_invariant_policy(
    tmp_path, monkeypatch, lifecycle
):
    monkeypatch.chdir(tmp_path)
    url, _ = lifecycle
    cli_run(tmp_path, url)
    config = tmp_path / "config.toml"
    rule = (
        "[[checks.invariants]]\n"
        'name = "never"\noperation = "read"\nassert = "response.status != 200"\n'
    )

    def run(*extra):
        args = ["test", str(tmp_path / "spec.json"), "--config", str(config)]
        args += ["--strategies", "stateful", "--report-dir", str(tmp_path / "rule"), "--seed", "42"]
        return CliRunner().invoke(main.app, [*args, *extra])

    config.write_text(config.read_text() + rule)
    result = run()
    assert result.exit_code == 1, (result.output, result.exception)
    report = read_report(tmp_path / "rule" / "run.json")
    assert {f.category for f in report.failures} == {"invariant_violation"}
    assert run("--fail-on", "server-error,contract,regression,perf,stateful").exit_code == 0
    assert run("--fail-on", "invariant").exit_code == 1


def fuzz_deletes(items, *phases):
    """Run only the delete operation through the named fuzzing phases, accepting every delete."""
    items.config.strategies.stateful.enabled = False
    for name in phases:
        getattr(items.config.strategies, name).enabled = True
    items.config.selection.operation_ids = ["remove"]
    items.config.limits.max_examples_per_op = 20
    items.answer = lambda method, key: 204
    assert items.execute().status == "completed"
    return [call for call in items.calls if call[0] == "DELETE"]


def test_generated_deletes_wait_for_every_reading_phase(items):
    """Reads in every fuzzing phase run before delete fuzzing removes the rows they need."""
    items.config.strategies.stateful.enabled = False
    for name in ("positive", "negative", "boundary"):
        getattr(items.config.strategies, name).enabled = True
    items.config.selection.operation_ids = ["read", "remove"]
    items.config.limits.max_examples_per_op = 20
    assert items.execute().status == "completed"
    methods = [method for method, _ in items.calls]
    assert max(i for i, m in enumerate(methods) if m == "GET") < methods.index("DELETE")
    started = [e.payload["phase"] for e in items.events if e.type == "phase_started"]
    assert started == ["positive", "negative", "boundary", "deletes"]
    # Every phase still sends its own delete cases, over more than one valid identifier.
    deletes = [c for c in items.cases if c.request.method == "DELETE"]
    assert {c.phase for c in deletes} == {"positive", "negative", "boundary"}
    valid = {p for m, p in items.calls if m == "DELETE" and p.rpartition("/")[2].isdigit()}
    assert len(valid) > 2, valid


@pytest.mark.parametrize("phase", ["positive", "boundary"])
def test_a_delete_failing_on_a_later_identifier_is_found(items, phase):
    """The first accepted identifier must not end delete testing."""
    accepted: list[str] = []

    def answer(method, key):
        if method != "DELETE" or not key.isdigit():
            return 404
        if not accepted:
            accepted.append(key)
        return 204 if key == accepted[0] else 500

    items.config.strategies.stateful.enabled = False
    getattr(items.config.strategies, phase).enabled = True
    items.config.selection.operation_ids = ["remove"]
    items.config.limits.max_examples_per_op = 20
    items.answer = answer
    assert items.execute().status == "completed"
    assert items.found, "a failure on a second identifier was never sent"
    first, _, replays = items.found[0]
    assert first.response.status == 500 and first.request.path["item_id"] != int(accepted[0])
    assert len(replays) == 3 and items.label(first, replays) == "deterministic"


def test_user_delete_cases_run_in_the_user_phase(items):
    items.config.strategies.stateful.enabled = False
    items.config.selection.operation_ids = ["remove"]
    items.answer = lambda method, key: 204
    rows = "cases:\n" + "  - {operation: remove, path_parameters: {item_id: 5}}\n" * 3
    assert items.execute(user_yaml=rows).status == "completed"
    assert [c.phase for c in items.cases] == ["user"] * 3


def test_created_resource_that_cannot_be_read_is_reported(items):
    """The read is a documented 404, which alone would pass as a gone identifier."""
    items.config.limits.max_examples_per_op = 10
    items.answer = lambda method, key: 404 if method == "GET" and key in items.items else None
    assert items.execute().status == "completed"
    first, _, replays = next(row for row in items.found if row[0].step_index)
    assert first.response.status == 404 and len(replays) == 3
    assert items.label(first, replays, "stateful_inconsistency") == "deterministic"


def test_only_a_201_create_makes_a_resource_expected(items):
    """A 200 may return a row the sequence does not own, so its absence proves nothing."""
    responses = items.doc["paths"]["/items"]["post"]["responses"]
    responses["200"] = responses.pop("201")
    items.items["7"] = {"id": 7, "name": "existing"}
    items.existing = 200
    items.answer = lambda method, key: 404 if method == "GET" and key == "7" else None
    items.config.limits.max_examples_per_op = 20
    assert items.execute().status == "completed"
    assert not items.found


@pytest.mark.parametrize("refusal", [400, 404])
def test_replay_judges_input_only_if_its_refusal_was_about_the_input(items, refusal):
    """A recorded 404 came from the row being gone, so a later success proves nothing."""
    items.config.strategies.stateful.enabled = False
    items.config.strategies.negative.enabled = True
    items.config.selection.operation_ids = ["remove"]
    items.config.checks.enabled = ["negative_data_rejection"]
    items.answer = lambda method, key: refusal
    assert items.execute().status == "completed"
    recorded = [c for c in items.cases if c.response.status == refusal]
    items.answer = lambda method, key: 204
    replayed = replay_cases(items.config, recorded, items.doc)
    verdicts = {check.result for case in replayed for check in case.checks}
    assert recorded and verdicts == ({"fail"} if refusal == 400 else {"skip"})
