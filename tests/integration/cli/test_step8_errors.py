"""Step 8 R-22 and R-23: exit codes at the engine boundary, and referenced security schemes."""

import json
import socket

import pytest

from api_sentinel.contracts.results import CaseRecord, RequestRecord
from tests.integration.cli.test_step5_cli import invoke, workspace
from tests.integration.engine.scripted import serve
from tests.unit.reports.test_exports import example

__all__ = ["workspace"]
OK = {"200": {"description": "ok"}}
SPEC = {
    "openapi": "3.0.3",
    "info": {"title": "Errors", "version": "1"},
    "paths": {
        "/a": {
            "get": {"operationId": "read", "responses": OK},
            "post": {"operationId": "write", "responses": OK},
        }
    },
}
CRUD = '[strategies.stateful.options.crud]\ncreate = "write"\nread = "{read}"\nupdate = "write"\n'
CRUD += 'delete = "write"\nchanges = {{ a = 1 }}\n'


@pytest.fixture
def project(workspace):
    (workspace / "spec.json").write_text(json.dumps(SPEC))
    return workspace


@pytest.mark.parametrize("save", [False, True])
@pytest.mark.parametrize(
    ("toml", "extra", "said"),
    [
        ("", ["--auth", "bearer:env:STEP8_UNSET"], "env:STEP8_UNSET"),
        ('[selection]\nmethods = ["POST"]\n', ["--strategies", "performance"], "No safe"),
        (CRUD.format(read="read"), ["--strategies", "stateful"], "CRUD"),
        (CRUD.format(read="absent"), ["--strategies", "stateful"], "CRUD"),
        (
            '[strategies.stateful.options]\nreset_url = "http://192.0.2.1/r"\n',
            ["--strategies", "stateful"],
            "Reset",
        ),
        ('[[checks.invariants]]\nname = "x"\noperation = "*"\nassert = "import os"\n', [], ""),
    ],
    ids=["credential", "no-safe-operation", "crud", "crud-unknown", "reset", "invariant"],
)
def test_a_correctable_setting_is_a_usage_error(project, toml, extra, said, save):
    (project / "sentinel.toml").write_text("seed = 7\n" + toml)
    with serve(lambda *_: (200, {})) as (url, calls):
        result = invoke(
            "test", "spec.json", "--base-url", url, *extra, *(["--save"] if save else [])
        )
    assert result.exit_code == 2, result.output
    assert said in result.stderr and "internal" not in result.stderr
    assert not calls


def test_an_internal_error_keeps_its_own_code(project, monkeypatch):
    """A ValueError from the engine's own code is a defect in the tool, not in the settings."""
    from api_sentinel.engine import transport

    def broken(*args, **kwargs):
        raise KeyError("unexpected")

    monkeypatch.setattr(transport, "check", broken)
    with serve(lambda *_: (200, {})) as (url, _):
        result = invoke("test", "spec.json", "--base-url", url)
    assert result.exit_code == 4, result.output


def exported(project, url, **case):
    item = example()
    item.case = CaseRecord.model_validate(item.case.model_dump() | {"operation_id": "read"} | case)
    item.case.request = RequestRecord(method="GET", path_template="/a")
    item.base_url, item.specification = url, SPEC
    (project / "failure.json").write_text(item.model_dump_json())
    return invoke("replay", "failure.json")


def closed_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{probe.getsockname()[1]}"


def test_replay_failures_keep_their_meaning(project, monkeypatch):
    assert exported(project, closed_port()).exit_code == 3
    # The document no longer has the operation, which the caller can correct.
    assert exported(project, closed_port(), operation_id="gone").exit_code == 2

    def unknown(*args, **kwargs):
        raise socket.gaierror("no such host")

    monkeypatch.setattr(socket, "getaddrinfo", unknown)
    result = exported(project, "http://localhost:9")
    assert result.exit_code == 3, result.output


LINKED = {
    "openapi": "3.0.3",
    "info": {"title": "Linked", "version": "1"},
    "paths": {
        "/items": {
            "post": {
                "operationId": "create",
                "responses": {
                    "201": {
                        "description": "new",
                        "links": {
                            "read": {
                                "operationId": "read",
                                "parameters": {"item_id": "$response.body#/id"},
                            }
                        },
                    }
                },
            }
        },
        "/items/{item_id}": {
            "get": {
                "operationId": "read",
                "parameters": [
                    {
                        "in": "path",
                        "name": "item_id",
                        "required": True,
                        "schema": {"type": "integer"},
                    }
                ],
                "responses": OK,
            }
        },
    },
}


@pytest.mark.parametrize("target", ["closed", "drops"])
def test_a_sequence_replay_against_a_dead_target_exits_3(project, target):
    (project / "spec.json").write_text(json.dumps(LINKED))
    dead = []

    def answer(method, path, body):
        if dead:
            return None
        return (201, {"id": 5}) if method == "POST" else (200, {})

    with serve(answer) as (url, _):
        args = ["--strategies", "stateful", "--save", "--report-dir", "o", "--max-examples", "5"]
        assert invoke("test", "spec.json", "--base-url", url, *args).exit_code == 0
        run_id = json.loads((project / "o" / "run.json").read_text())["run"]["id"]
        if target == "drops":
            dead.append(True)
            replay_dead(run_id)
    if target == "closed":
        replay_dead(run_id)


def replay_dead(run_id):
    from api_sentinel.server.services import Services
    from api_sentinel.store.repo import Conflict, Repository

    repo = Repository.open()
    try:
        sequence = next(c.sequence_id for c in repo.cases(run_id) if c.step_index == 1)
        # The server answers 409 for any Conflict, so an outage has to stay one.
        with pytest.raises(Conflict) as refused:
            Services(repo).replay_sequence(run_id, sequence)
        assert type(refused.value) is Conflict, "the server maps errors by exact type"
    finally:
        repo.engine.dispose()
    result = invoke("replay-sequence", run_id, sequence)
    assert result.exit_code == 3, result.output


def secured(alias):
    scheme = {"type": "apiKey", "in": "header", "name": "X-Key"}
    schemes = {"Real": scheme, "Alias": {"$ref": "#/components/securitySchemes/Real"}}
    operation = {"operationId": "me", "responses": OK, "security": [{alias: []}]}
    return {
        "openapi": "3.0.3",
        "info": {"title": "Secured", "version": "1"},
        "components": {"securitySchemes": schemes},
        "paths": {"/me": {"get": operation}},
    }


@pytest.mark.parametrize("alias", ["Real", "Alias"])
@pytest.mark.parametrize("matching", [True, False])
def test_a_referenced_scheme_is_judged_like_the_one_it_names(project, monkeypatch, alias, matching):
    monkeypatch.setenv("STEP8_KEY", "alias-key-value")
    (project / "spec.json").write_text(json.dumps(secured(alias)))
    auth = "api_key:header:X-Key:env:STEP8_KEY" if matching else "bearer:env:STEP8_KEY"
    with serve(lambda *_: (401, {})) as (url, _):
        result = invoke(
            "test",
            "spec.json",
            "--base-url",
            url,
            "--auth",
            auth,
            "--report-dir",
            "o",
            "--strategies",
            "positive",
        )
    warned = "requires an API key (header X-Key), which is not configured" in result.stderr
    assert warned != matching
    # Refusing the credentials an operation asks for is a failure. Refusing others is not.
    failures = json.loads((project / "o" / "run.json").read_text())["failures"]
    refused = [f for f in failures if f["check_name"] == "positive_data_acceptance"]
    assert bool(refused) == matching


def test_a_corpus_replay_against_a_closed_port_is_unreachable(project):
    """Independent requests stop at the first failed connection, not at a spent budget."""
    from api_sentinel.cli import execution
    from api_sentinel.cli.configuration import config_for
    from api_sentinel.store.repo import Conflict

    case = example().case
    case.operation_id = "read"
    case.request = RequestRecord(method="GET", path_template="/a")
    config = config_for({}, base_url=closed_port())
    with pytest.raises(Conflict) as refused:
        execution.replay_cases(execution.engine_adapter(), config, [case] * 2, SPEC, partial=True)
    assert execution.unreachable(refused.value)
