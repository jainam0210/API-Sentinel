"""R-33: a replay recognises a failure that recurs, whichever check reported it."""

import json

import pytest
from typer.testing import CliRunner

from api_sentinel.cli import main
from api_sentinel.cli.execution import violations
from api_sentinel.cli.output import read_report
from api_sentinel.contracts.config import Checks
from api_sentinel.contracts.results import CaseRecord
from api_sentinel.engine import orchestrator
from api_sentinel.server.services import Services
from api_sentinel.store.repo import Repository
from tests.integration.engine.scripted import serve
from tests.integration.engine.test_stateful import Items

DOC = {
    "openapi": "3.0.3",
    "info": {"title": "Reservations", "version": "1"},
    "paths": {
        "/reservations": {
            "post": {
                "operationId": "createReservation",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["copies"],
                                "additionalProperties": False,
                                "properties": {"copies": {"type": "integer"}},
                            }
                        }
                    },
                },
                "responses": {
                    "201": {"description": "created"},
                    "400": {"description": "refused"},
                },
            }
        }
    },
}
# The strategy whose input fails the check, and the answer that fails it.
ACCEPTANCE = [
    ("positive_data_acceptance", "positive", 400),
    ("negative_data_rejection", "negative", 201),
]


@pytest.mark.parametrize(("check", "strategy", "wrong"), ACCEPTANCE)
def test_a_recurring_acceptance_failure_is_recognised_everywhere(
    tmp_path, monkeypatch, check, strategy, wrong
):
    """The label, `api-sentinel replay` and the dashboard replay agree on the same failure."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "recur.db"))
    (tmp_path / "spec.json").write_text(json.dumps(DOC))
    answer = [wrong]
    invoke = CliRunner().invoke
    with serve(lambda *_: (answer[0], {})) as (url, _):
        (tmp_path / "sentinel.toml").write_text(
            f'base_url = "{url}"\nseed = 7\n[limits]\nmax_requests_total = 200\n'
            f'max_examples_per_op = 5\nrate_limit_rps = 200\n[checks]\nenabled = ["{check}"]\n'
        )
        args = ["test", "spec.json", "--strategies", strategy, "--report-dir", "out", "--save"]
        # A refused valid input is only a potential defect, which does not fail the run.
        assert invoke(main.app, args).exit_code in (0, 1)
        report = read_report(tmp_path / "out" / "run.json")
        [failure] = report.failures
        assert failure.check_name == check

        args = ["report", report.run.id, "--format", "json", "--failure-id", failure.id]
        exported = invoke(main.app, args).stdout
        (tmp_path / "failure.json").write_text(exported)
        command = invoke(main.app, ["replay", "failure.json"])
        repo = Repository.open()
        try:
            original, minimized = repo.failure_cases(failure.id)
            dashboard = violations(Services(repo).replay(failure.id))
        finally:
            repo.engine.dispose()
        assert {
            "label": failure.reproducibility,
            "command": (command.exit_code, "did not recur" in command.stderr),
            "dashboard": dashboard == violations(minimized or original),
        } == {"label": "deterministic", "command": (1, False), "dashboard": True}

        # Captures made before the fix can hold an empty message.
        older = json.loads(exported)
        for item in older["case"]["checks"]:
            item["message"] = ""
        (tmp_path / "older.json").write_text(json.dumps(older))
        assert invoke(main.app, ["replay", "older.json"]).exit_code == 1

        # A repaired API must still replay as repaired.
        answer[0] = 201 if wrong == 400 else 400
        assert invoke(main.app, ["replay", "failure.json"]).exit_code == 0


CHECKED = {
    "openapi": "3.0.3",
    "info": {"title": "Checks", "version": "1"},
    "paths": {
        "/x": {
            "get": {
                "operationId": "get",
                "parameters": [
                    {
                        "in": "query",
                        "name": "n",
                        "required": True,
                        "schema": {"type": "integer"},
                    }
                ],
                "responses": {
                    "200": {
                        "description": "ok",
                        "headers": {"X-Count": {"required": True, "schema": {"type": "integer"}}},
                        "content": {
                            "application/json": {
                                "schema": {"type": "object", "required": ["id", "name"]}
                            }
                        },
                    }
                },
            }
        }
    },
}


@pytest.mark.parametrize("mode", ["positive", "negative"])
@pytest.mark.parametrize("status", [200, 201, 302, 400, 401, 404, 409, 418, 422, 429, 500, 503])
def test_every_check_replays_to_the_same_identity(mode, status):
    """The generated case is checked with its metadata. The replay has only the record."""
    with serve(lambda *_: (status, {})) as (url, _):
        sink = Items(url)
        sink.doc = CHECKED
        sink.config.strategies.stateful.enabled = False
        getattr(sink.config.strategies, mode).enabled = True
        sink.config.checks.enabled = Checks().enabled
        sink.config.limits.max_examples_per_op = 3
        assert sink.execute().status == "completed"
        generated = [c for c in sink.cases if c.phase == mode]
        assert generated
        for case in generated:
            stored = CaseRecord.model_validate_json(case.model_dump_json())
            [again] = orchestrator.replay_cases(sink.config, [stored], CHECKED)
            assert violations(again) == violations(case)


def test_a_user_case_answered_with_a_redirect_is_not_a_refusal():
    """Only a generated case is known to be valid, so its record decides how it is replayed."""
    with serve(lambda *_: (302, {})) as (url, _):
        sink = Items(url)
        sink.doc = CHECKED
        sink.config.strategies.stateful.enabled = False
        sink.config.checks.enabled = Checks().enabled
        sink.execute(user_yaml="cases:\n  - operation: get\n    query: {n: 1}\n")
        [case] = [c for c in sink.cases if c.phase == "user"]
        [again] = orchestrator.replay_cases(sink.config, [case], CHECKED)
        for record in (case, again):
            assert "positive_data_acceptance" not in {found[0] for found in violations(record)}


@pytest.mark.parametrize("check", ["plugin.has_name", "named"])
def test_a_check_that_the_replay_did_not_run_is_not_reported_as_repaired(
    tmp_path, monkeypatch, check
):
    """A plugin has no place in an export, and an invariant needs the run's configuration."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "unrun.db"))
    (tmp_path / "spec.json").write_text(json.dumps(DOC))
    (tmp_path / "plugin.py").write_text(
        "from api_sentinel.engine.plugins import check\n\n\n"
        "@check\ndef has_name(request, response):\n    return 'name' in response['body']\n"
    )
    invoke = CliRunner().invoke
    with serve(lambda *_: (201, {})) as (url, _):
        plain = f'base_url = "{url}"\n[limits]\nmax_examples_per_op = 1\nrate_limit_rps = 200\n'
        plain += '[checks]\nenabled = ["not_a_server_error"]\n'
        (tmp_path / "plain.toml").write_text(plain)
        invariant = (
            '[[checks.invariants]]\nname = "named"\noperation = "*"\n'
            'assert = "response.status == 400"\n'
        )
        named = check == "named"
        (tmp_path / "sentinel.toml").write_text(plain + (invariant if named else ""))
        args = ["test", "spec.json", "--strategies", "positive", "--report-dir", "out", "--save"]
        ran = invoke(main.app, args + ([] if named else ["--plugin", "plugin.py"]))
        assert ran.exit_code in (0, 1), ran.stderr
        report = read_report(tmp_path / "out" / "run.json")
        [failure] = [f for f in report.failures if f.check_name == check]
        assert failure.reproducibility == "deterministic"
        args = ["report", report.run.id, "--format", "json", "--failure-id", failure.id]
        (tmp_path / "failure.json").write_text(invoke(main.app, args).stdout)
        again = invoke(main.app, ["replay", "failure.json", "--config", "plain.toml"])
        assert (again.exit_code, "did not run the check" in again.stderr) == (2, True)
        if named:
            again = invoke(main.app, ["replay", "failure.json", "--config", "sentinel.toml"])
            assert again.exit_code == 1
