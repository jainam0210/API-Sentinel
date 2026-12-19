from copy import deepcopy
from pathlib import Path

import pytest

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


def test_pinned_oasdiff_breaking_and_changelog():
    try:
        executable = oasdiff_runner.binary()
    except oasdiff_runner.DiffError:
        pytest.skip("Pinned oasdiff binary is unavailable")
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
    request = next(change for change in report.changes if change.direction == "request")
    response = next(change for change in report.changes if change.direction == "response")
    assert request.severity == "breaking" and request.operation_id == "catalog"
    assert request.old == {"in": "query", "name": "limit", "schema": {"type": "integer"}}
    assert request.new["required"]
    assert "client → server" in request.explanation
    assert response.severity == "non_breaking"
    assert response.old == {"type": "string"} and response.new is None
    assert "server → client" in response.explanation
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
