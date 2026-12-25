import hashlib
import json

from fastapi.testclient import TestClient

from api_sentinel.server.app import app, create_app
from tests.fixtures import mock_data as data
from tests.unit.store.test_repository import repository  # noqa: F401


def test_contracts_v10_openapi():
    document = app.openapi()
    assert document["info"]["version"] == "10.1.0"
    routes = {name: document[name] for name in ("paths", "components")}
    serialized = json.dumps(routes, sort_keys=True).encode()
    assert (
        hashlib.sha256(serialized).hexdigest()
        == "975391f110c2f05b3e6ada0f3103720a7483499916930b83e36a83381a03dd89"
    )


def test_invalid_auth_never_echoed(repo):
    config = data.config.model_dump(mode="json")
    config["auth"] = {"kind": "bearer", "values": {"token": "CANARY_PLAINTEXT"}}
    with TestClient(create_app(repo), base_url="http://127.0.0.1") as client:
        response = client.post("/api/v1/runs", json=config)
    assert response.status_code == 422
    assert "CANARY_PLAINTEXT" not in response.text


def test_bearer_required_when_server_token_is_configured(repo, monkeypatch):
    monkeypatch.setenv("API_SENTINEL_TOKEN", "CANARY_SERVER")
    with TestClient(create_app(repo), base_url="http://127.0.0.1") as client:
        assert client.get("/api/v1/projects").status_code == 401
        response = client.get("/api/v1/projects", headers={"Authorization": "Bearer CANARY_SERVER"})
        assert response.status_code == 200
        assert response.json() == []


def test_non_loopback_without_token_is_denied(repo, monkeypatch):
    monkeypatch.delenv("API_SENTINEL_TOKEN", raising=False)
    with TestClient(create_app(repo), base_url="http://192.0.2.12") as client:
        assert client.get("/api/v1/projects").status_code == 401
