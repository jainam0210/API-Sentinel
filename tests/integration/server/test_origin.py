"""R-29: a page on another site cannot change anything through the visitor's browser."""

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from api_sentinel.cli import main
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


@pytest.mark.parametrize(
    ("host", "status"),
    [
        ("127.0.0.1", 200),
        ("127.0.0.2", 200),
        ("127.255.255.254", 200),
        ("localhost", 200),
        ("[::1]", 200),
        ("128.0.0.1", 401),
        ("192.168.0.1", 401),
        ("127.0.0.1.attacker.example", 401),
    ],
)
def test_every_loopback_address_is_local_without_a_token(repo, monkeypatch, host, status):
    """The Host header and the bound address are judged alike."""
    monkeypatch.delenv("API_SENTINEL_TOKEN", raising=False)
    app = create_app(repo)
    with TestClient(app, base_url=f"http://{host}:8080") as client:
        assert client.get("/api/v1/projects").status_code == status
    with TestClient(app, base_url=f"http://{host}:8080") as client:
        response = client.get("/api/v1/projects", headers={"Host": "127.0.0.1:8080"})
        assert response.status_code == status


@pytest.mark.parametrize(("host", "code"), [("127.0.0.2", 0), ("::1", 0), ("0.0.0.0", 2)])
def test_serve_binds_any_loopback_address_without_a_token(monkeypatch, host, code):
    monkeypatch.delenv("API_SENTINEL_TOKEN", raising=False)
    bound = []
    monkeypatch.setattr(main.uvicorn, "run", lambda *_, host, port: bound.append(host))
    assert CliRunner().invoke(main.app, ["serve", "--host", host]).exit_code == code
    assert bound == ([host] if code == 0 else [])
