import json
from copy import deepcopy
from pathlib import Path

import pytest
from typer.testing import CliRunner

from api_sentinel.cli.main import app
from api_sentinel.contracts.results import DiffRequest
from api_sentinel.diff import oasdiff_runner, policy
from api_sentinel.diff.explain import direction
from api_sentinel.diff.model import Source, normalize


def spec():
    return {
        "openapi": "3.0.3",
        "info": {"title": "Catalog", "version": "1"},
        "paths": {
            "/items": {
                "get": {
                    "operationId": "catalog",
                    "parameters": [{"in": "query", "name": "limit", "schema": {"type": "integer"}}],
                    "responses": {
                        "200": {
                            "description": "OK",
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "properties": {"name": {"type": "string"}},
                                    }
                                }
                            },
                        }
                    },
                }
            }
        },
    }


def test_pinned_oasdiff_breaking_and_changelog(monkeypatch):
    executable = oasdiff_runner.binary()
    invoke = oasdiff_runner.invoke
    results = {}

    def capture(exe, directory, command, *args):
        output = invoke(exe, directory, command, *args)
        results[command] = output
        return output

    monkeypatch.setattr(oasdiff_runner, "invoke", capture)
    assert Path(executable).is_file()
    old = spec()
    new = deepcopy(old)
    operation = new["paths"]["/items"]["get"]
    operation["parameters"][0]["required"] = True
    operation["responses"]["200"]["content"]["application/json"]["schema"]["properties"].pop("name")
    report = oasdiff_runner.run(
        DiffRequest(project_id="p", old_version_id="1", new_version_id="2"), old, new
    )
    assert report.oasdiff_version == "1.46.0"
    assert results.keys() == {"--version", "changelog", "breaking"}
    assert {item["id"] for item in json.loads(results["breaking"])} == {
        "request-parameter-became-required"
    }
    assert len(json.loads(results["changelog"])) == 2
    request = next(change for change in report.changes if change.direction == "request")
    response = next(change for change in report.changes if change.direction == "response")
    assert request.severity == "breaking" and request.operation_id == "catalog"
    assert request.old == {"in": "query", "name": "limit", "schema": {"type": "integer"}}
    assert request.new["required"]
    assert "client → server" in request.explanation
    assert "Existing clients may send requests the new server rejects." in request.explanation
    assert response.severity == "non_breaking"
    assert response.old == {"type": "string"} and response.new is None
    assert "server → client" in response.explanation
    assert (
        "Existing clients already handle responses where this field is absent."
        in response.explanation
    )
    assert policy.fails(report, "breaking")
    assert policy.fails(report, "potentially_breaking")
    assert not policy.fails(report, None)
    assert "became required" in policy.markdown(report)


def test_severity_mapping_and_fallback_direction():
    source = Source(spec(), {})
    item = normalize(
        {
            "id": "api-path-removed",
            "text": "removed",
            "operation": "GET",
            "path": "/items",
            "level": "WARN",
        },
        source,
        source,
    )
    assert item.severity == "potentially_breaking"
    assert item.direction == "both"
    assert direction("request-body-required") == "request"
    assert direction("response-header-required") == "response"
    with pytest.raises(ValueError, match="severity"):
        normalize({"id": "checking", "text": "text", "level": 4}, source, source)


def test_required_property_has_opposite_consequences_for_request_and_response():
    old = spec()
    operation = old["paths"]["/items"]["get"]
    schema = operation["responses"]["200"]["content"]["application/json"]["schema"]
    operation["requestBody"] = {"content": {"application/json": {"schema": deepcopy(schema)}}}
    new = deepcopy(old)
    operation = new["paths"]["/items"]["get"]
    for content in (operation["requestBody"], operation["responses"]["200"]):
        content["content"]["application/json"]["schema"]["required"] = ["name"]
    report = oasdiff_runner.run(
        DiffRequest(project_id="p", old_version_id="1", new_version_id="2"), old, new
    )
    assert len(report.changes) == 2
    request = next(change for change in report.changes if change.direction == "request")
    response = next(change for change in report.changes if change.direction == "response")
    assert request.severity == "breaking"
    assert "Existing clients may send requests the new server rejects." in request.explanation
    assert response.severity == "non_breaking"
    assert (
        "Existing clients already accept this property when it is present." in response.explanation
    )
    for change in (request, response):
        assert change.old == schema
        assert change.new == {**schema, "required": ["name"]}


@pytest.mark.parametrize(
    "change,expected",
    [("breaking", (1, 1)), ("warning", (0, 1)), ("unchanged", (0, 0))],
)
def test_diff_cli_policy_exit_codes(tmp_path, change, expected):
    old = spec()
    new = deepcopy(old)
    parameters = new["paths"]["/items"]["get"]["parameters"]
    if change == "breaking":
        parameters[0]["required"] = True
    elif change == "warning":
        parameters.clear()
    paths = [tmp_path / name for name in ("old.json", "new.json")]
    for path, document in zip(paths, (old, new), strict=True):
        path.write_text(json.dumps(document))
    runner = CliRunner()
    for threshold, code in zip(("breaking", "potentially_breaking"), expected, strict=True):
        result = runner.invoke(
            app, ["diff", *map(str, paths), "--fail-on", threshold, "--format", "json"]
        )
        assert result.exit_code == code, (result.output, result.exception)
        assert bool(json.loads(result.stdout)["changes"]) == (change != "unchanged")
