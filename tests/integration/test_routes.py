import asyncio
import inspect
import re

import httpx
import pytest
from pydantic import TypeAdapter

from api_sentinel.contracts.results import Event
from api_sentinel.server.app import app
from api_sentinel.server.routes.mock import router
from tests.fixtures import mock_data as data

routes = {(m, "/api/v1" + r.path): r for r in router.routes for m in r.methods}
endpoints = [
    (method.upper(), path) for path, methods in app.openapi()["paths"].items() for method in methods
]


async def request(method, path, **kwargs):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        return await client.request(method, path, **kwargs)


def body_for(route):
    if not route.body_field:
        return None
    return {
        "Name": {"name": "Demo"},
        "SpecImport": {
            "name": "Catalog",
            "project_id": "p",
            "source_kind": "paste",
            "source": "{}",
            "label": "v1",
        },
        "TargetInput": data.target.model_dump(mode="json", exclude={"id"}),
        "ConfigInput": data.saved.model_dump(mode="json", exclude={"id"}),
        "RunConfig": data.config.model_dump(mode="json"),
        "Comparison": {"project_id": "p", "run_a": "base", "run_b": "r"},
        "DiffRequest": {"project_id": "p", "old_version_id": "v", "new_version_id": "v2"},
        "Settings": {},
    }[inspect.signature(route.endpoint).parameters["body"].annotation.__name__]


@pytest.mark.parametrize("method,path", endpoints)
def test_response(method, path):
    url = re.sub(r"{[^}]+}", "r", path)
    if path.endswith("/events"):
        response = asyncio.run(request(method, url, headers={"Last-Event-ID": "2"}))
        assert response.headers["content-type"].startswith("text/event-stream")
        frames = response.text.strip().split("\n\n")
        assert len(frames) == 2
        for frame, expected in zip(frames, data.events[2:], strict=True):
            fields = dict(line.split(": ", 1) for line in frame.splitlines())
            assert fields["id"] == str(expected.seq)
            assert fields["event"] == expected.type
            assert Event.model_validate_json(fields["data"]) == expected
        return
    route = routes[method, path]
    assert route.response_model is not None
    formats = (
        (data.exports if path.startswith("/api/v1/reports") else ["json", "pytest", "curl"])
        if path.endswith("/export")
        else [None]
    )
    for fmt in formats:
        response = asyncio.run(
            request(method, url, json=body_for(route), params={"format": fmt} if fmt else {})
        )
        assert response.status_code == 200, response.text
        result = TypeAdapter(route.response_model).validate_json(response.content, strict=True)
        if fmt:
            assert result.format == fmt


def test_invalid_auth_never_echoed():
    config = data.config.model_dump(mode="json")
    config["auth"] = {"kind": "bearer", "values": {"token": "CANARY_PLAINTEXT"}}
    response = asyncio.run(request("POST", "/api/v1/runs", json=config))
    assert response.status_code == 422
    assert "CANARY_PLAINTEXT" not in response.text
