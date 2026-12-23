"""Step 3M smoke step 9: the server can serve the built SPA without changing the API."""

import pytest
from fastapi.testclient import TestClient

from api_sentinel.server.app import create_app
from tests.unit.store.test_repository import repository  # noqa: F401


@pytest.fixture
def built(tmp_path):
    root = tmp_path / "web"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>spa</title>")
    (root / "assets" / "app.js").write_text("console.log('app')")
    (tmp_path / "secret.txt").write_text("outside the build")
    return root


def client(repo, **kwargs):
    return TestClient(create_app(repo), base_url="http://127.0.0.1", **kwargs)


def test_built_spa_and_deep_links_leave_the_api_unchanged(repo, built, monkeypatch):
    monkeypatch.delenv("API_SENTINEL_TOKEN", raising=False)
    monkeypatch.setenv("API_SENTINEL_WEB_DIR", str(built))
    with client(repo) as web:
        for path in ("/", "/projects", "/runs/abc/live", "/failures/groups/g"):
            page = web.get(path)
            assert page.status_code == 200 and "<title>spa</title>" in page.text, path
        asset = web.get("/assets/app.js")
        assert asset.status_code == 200 and "javascript" in asset.headers["content-type"]
        for missing in (
            "/api",
            "/api/v1/nothing",
            "/assets/absent.js",
            "/assets/%2e%2e/%2e%2e/secret.txt",
        ):
            reply = web.get(missing)
            assert reply.status_code == 404 and "spa" not in reply.text, missing
            assert "outside the build" not in reply.text
        assert web.get("/api/v1/projects").json() is not None
        # A known path with the wrong method stays 405, and pages accept no writes.
        assert web.get("/api/v1/failures/f/replay").status_code == 405
        assert web.post("/projects").status_code == 404
        assert web.get("/openapi.json").json()["info"]["title"] == "API Sentinel"


def test_token_still_guards_pages_and_api(repo, built, monkeypatch):
    monkeypatch.setenv("API_SENTINEL_WEB_DIR", str(built))
    monkeypatch.setenv("API_SENTINEL_TOKEN", "local-test-token")
    with client(repo) as web:
        assert web.get("/").status_code == web.get("/api/v1/projects").status_code == 401


def test_nothing_is_served_without_a_build(repo, tmp_path, monkeypatch):
    monkeypatch.delenv("API_SENTINEL_TOKEN", raising=False)
    for value in (None, str(tmp_path / "absent")):
        if value is None:
            monkeypatch.delenv("API_SENTINEL_WEB_DIR", raising=False)
        else:
            monkeypatch.setenv("API_SENTINEL_WEB_DIR", value)
        with client(repo) as web:
            assert web.get("/").status_code == 404
