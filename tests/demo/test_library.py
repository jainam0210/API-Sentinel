from time import monotonic
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from openapi_spec_validator import validate

from demo.library.app import SPEC, create_app

DAY = "2030-06-12"
BOOKING = {"room_id": "maple", "day": DAY, "start_minute": 600, "duration_minutes": 60}
MARKER = "X-Demo-Defect"


def exercise(client: TestClient, defect: str) -> tuple[Any, float, int]:
    key = None
    if defect in {"LBR-05", "LBR-06", "LBR-07", "LBR-08"}:
        created = client.post("/reservations", json=BOOKING)
        assert created.status_code == 201
        assert MARKER not in created.headers
        key = created.json()["id"]
    if defect == "LBR-01":
        return client.get("/rooms/willow"), 0, 0
    if defect == "LBR-02":
        return client.get("/rooms/maple"), 0, 0
    if defect == "LBR-03":
        return client.post("/reservations", json=BOOKING | {"duration_minutes": 10}), 0, 0
    if defect == "LBR-04":
        return client.get(f"/rooms/maple/schedule?day={DAY}"), 0, 0
    if defect == "LBR-05":
        changed = client.patch(f"/reservations/{key}", json={"duration_minutes": 30})
        assert changed.status_code == 200
        assert changed.json()["duration_minutes"] == 30
        return client.get(f"/reservations/{key}"), 0, 0
    if defect == "LBR-06":
        cancelled = client.delete(f"/reservations/{key}")
        assert cancelled.status_code == 204
        return client.get(f"/reservations/{key}"), 0, 0
    if defect == "LBR-07":
        overlap = client.post("/reservations", json=BOOKING | {"start_minute": 630})
        return overlap, 0, 0
    assert defect == "LBR-08"
    started = monotonic()
    result = client.get(f"/rooms/maple/availability?day={DAY}")
    return result, monotonic() - started, 720


@pytest.mark.parametrize("defect", [f"LBR-{number:02d}" for number in range(1, 9)])
def test_defect_witness(defect: str) -> None:
    correct, correct_seconds, minutes = exercise(TestClient(create_app()), defect)
    defective, defective_seconds, _ = exercise(TestClient(create_app("defective")), defect)
    masked, _, _ = exercise(TestClient(create_app("defective", markers=False)), defect)
    assert correct.headers.get(MARKER) is None
    assert defective.headers[MARKER] == defect
    assert masked.headers.get(MARKER) is None
    assert masked.status_code == defective.status_code
    assert masked.content == defective.content
    if defect == "LBR-01":
        assert correct.json()["equipment"] == []
        assert "equipment" not in defective.json()
    elif defect == "LBR-02":
        assert type(correct.json()["capacity"]) is int
        assert defective.json()["capacity"] == str(correct.json()["capacity"])
    elif defect == "LBR-03":
        assert (correct.status_code, defective.status_code) == (400, 201)
        assert defective.json()["duration_minutes"] == 10
    elif defect == "LBR-04":
        assert correct.json() == {"items": []}
        assert defective.headers["content-type"].startswith("text/plain")
        assert defective.text == "No reservations"
    elif defect == "LBR-05":
        assert correct.json()["duration_minutes"] == 30
        assert defective.json()["duration_minutes"] == 60
    elif defect == "LBR-06":
        assert (correct.status_code, defective.status_code) == (404, 200)
    elif defect == "LBR-07":
        assert (correct.status_code, defective.status_code) == (409, 201)
    else:
        assert correct.json() == defective.json() == {"available_minutes": minutes}
        assert defective_seconds >= 0.10
        assert defective_seconds - correct_seconds >= 0.08


def test_published_library_spec_and_manifest() -> None:
    client = TestClient(create_app())
    assert client.get("/health").json() == {"status": "ok"}
    spec = client.get("/openapi.yaml")
    assert spec.content == SPEC.read_bytes()
    document = yaml.safe_load(spec.content)
    assert document["openapi"] == "3.1.0"
    validate(document)
    manifest = yaml.safe_load(SPEC.with_name("manifest.yaml").read_text())
    assert manifest["dataset"] == "held-out"
    assert manifest["marker_header"] == MARKER
    assert {item["id"] for item in manifest["defects"]} == {
        f"LBR-{number:02d}" for number in range(1, 9)
    }
    for item in manifest["defects"]:
        method, path = item["endpoint"].split()
        assert method.lower() in document["paths"][path]
