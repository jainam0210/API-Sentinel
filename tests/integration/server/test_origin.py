"""R-29: a page on another site cannot change anything through the visitor's browser."""

import pytest
from fastapi.testclient import TestClient

from api_sentinel.server.app import create_app
from tests.unit.store.test_repository import repository  # noqa: F401


@pytest.fixture
def client(repo):
    with TestClient(create_app(repo), base_url="http://127.0.0.1:8080") as client:
        yield client


@pytest.mark.parametrize(
    "origin",
    [
        "https://attacker.example",
        "null",
        "http://127.0.0.1:9999",
        "http://127.0.0.1",
        "http://localhost:8080",
        "http://127.0.0.1:8080.attacker.example",
        "http://127.0.0.1:not-a-port",
        "",
    ],
)
def test_a_foreign_origin_cannot_change_state(client, repo, origin):
    before = [item.id for item in repo.projects()]
    for method, path in (("POST", "projects"), ("POST", "settings/gc"), ("PUT", "settings")):
        response = client.request(
            method, f"/api/v1/{path}", json={"name": "Forged"}, headers={"Origin": origin}
        )
        assert response.status_code == 403, (method, path)
    # The form a plain HTML page can post without a preflight.
    response = client.post("/api/v1/settings/gc", data={"a": "b"}, headers={"Origin": origin})
    assert response.status_code == 403
    assert [item.id for item in repo.projects()] == before
    assert client.get("/api/v1/projects", headers={"Origin": origin}).status_code == 200


@pytest.mark.parametrize("origin", ["http://127.0.0.1:8080", "http://127.0.0.1:5173", None])
def test_the_dashboard_and_command_line_clients_can(client, origin):
    headers = {"Origin": origin} if origin else {}
    response = client.post("/api/v1/projects", json={"name": "Mine"}, headers=headers)
    assert response.is_success


def test_default_ports_compare_equal(repo):
    with TestClient(create_app(repo), base_url="http://127.0.0.1") as client:
        for origin, status in (("http://127.0.0.1:80", 200), ("http://127.0.0.1:81", 403)):
            response = client.post(
                "/api/v1/projects", json={"name": origin}, headers={"Origin": origin}
            )
            assert (response.status_code == 403) is (status == 403)


def test_a_token_does_not_excuse_a_foreign_origin(repo, monkeypatch):
    monkeypatch.setenv("API_SENTINEL_TOKEN", "a-long-test-token")
    with TestClient(create_app(repo), base_url="http://sentinel.test") as client:
        headers = {"Authorization": "Bearer a-long-test-token"}
        for origin, blocked in (("http://sentinel.test", False), ("http://other.test", True)):
            response = client.post(
                "/api/v1/projects", json={"name": "x"}, headers={**headers, "Origin": origin}
            )
            assert (response.status_code == 403) is blocked
