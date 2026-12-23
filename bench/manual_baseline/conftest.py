import os
from collections.abc import Iterator

import httpx
import pytest


@pytest.fixture(scope="session")
def client() -> Iterator[httpx.Client]:
    base_url = os.environ.get("BOOKSTORE_BASE_URL", "http://127.0.0.1:8081")
    with httpx.Client(base_url=base_url, timeout=5.0) as client:
        yield client


@pytest.fixture(scope="session")
def api_key_headers() -> dict[str, str]:
    return {"X-API-Key": os.environ.get("BOOKSTORE_API_KEY", "bookstore-demo-key")}


@pytest.fixture(scope="session")
def bearer_headers() -> dict[str, str]:
    token = os.environ.get("BOOKSTORE_BEARER_TOKEN", "bookstore-demo-bearer")
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def clean_dataset(client: httpx.Client, bearer_headers: dict[str, str]) -> Iterator[None]:
    response = client.post("/reset", headers=bearer_headers)
    assert response.status_code == 204, response.text
    yield
    response = client.post("/reset", headers=bearer_headers)
    assert response.status_code == 204, response.text
