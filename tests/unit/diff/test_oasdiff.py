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


def body_spec(name, schema):
    document = spec()
    document["paths"]["/items"]["post"] = {
        "operationId": "add",
        "requestBody": {
            "content": {
                "application/json": {"schema": {"type": "object", "properties": {name: schema}}}
            }
        },
        "responses": {"200": {"description": "OK"}},
    }
    return document


REQUEST = DiffRequest(project_id="p", old_version_id="1", new_version_id="2")


@pytest.mark.parametrize("name", ["kind", "token_type"])
def test_narrowed_enum_is_breaking_whatever_the_property_is_called(tmp_path, name):
    """R-06: masking both sides used to hide the change on a secret-like name."""
    documents = [body_spec(name, {"type": "string", "enum": e}) for e in (["a", "b"], ["a"])]
    report = oasdiff_runner.run(REQUEST, *documents)
    (change,) = report.changes
    assert change.severity == "breaking" and name in change.explanation
    paths = [tmp_path / "old.json", tmp_path / "new.json"]
    for path, document in zip(paths, documents, strict=True):
        path.write_text(json.dumps(document))
    result = CliRunner().invoke(
        app, ["diff", *map(str, paths), "--fail-on", "breaking", "--format", "json"]
    )
    assert result.exit_code == 1, (result.output, result.exception)


def test_secret_named_property_keeps_its_schema_in_the_report_and_the_store():
    from api_sentinel.security.redact import redact_record

    old = body_spec("token", {"type": "string"})
    new = body_spec("token", {"type": "string"})
    schema = new["paths"]["/items"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    schema["required"] = ["token"]
    (change,) = oasdiff_runner.run(REQUEST, old, new).changes
    assert change.new == schema
    assert redact_record(change)["new"] == schema


@pytest.mark.parametrize(
    "old,new",
    [
        ({"type": "string", "default": "old-needle"}, {"type": "string", "default": "new`needle"}),
        ({"type": "string", "default": "old-needle"}, {"type": "string"}),
        ({"type": "string"}, {"type": "string", "default": "new-needle"}),
        # The report has random hex IDs and times. Neither can contain three digits and a point.
        ({"type": "number", "default": 731.25}, {"type": "number", "default": 947.25}),
    ],
)
@pytest.mark.parametrize("where", ["property", "parameter"])
def test_a_secret_default_is_compared_but_never_reported(old, new, where):
    documents = []
    for schema in (old, new):
        document = body_spec("password" if where == "property" else "name", {"type": "string"})
        operation = document["paths"]["/items"]["post"]
        if where == "property":
            content = operation["requestBody"]["content"]["application/json"]
            content["schema"]["properties"]["password"] = schema
        else:
            operation["parameters"] = [{"in": "query", "name": "api_key", "schema": schema}]
        documents.append(document)
    report = oasdiff_runner.run(REQUEST, *documents)
    assert report.changes
    text = report.model_dump_json()
    assert "needle" not in text and "731.25" not in text and "947.25" not in text


def test_an_ordinary_default_is_still_shown():
    documents = [body_spec("size", {"type": "string", "default": v}) for v in ("small", "large")]
    (change,) = oasdiff_runner.run(REQUEST, *documents).changes
    assert "small" in change.explanation and "large" in change.explanation
