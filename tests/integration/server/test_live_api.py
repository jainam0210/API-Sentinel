import json
from copy import deepcopy
from threading import Thread

import pytest
from fastapi.testclient import TestClient

from api_sentinel.analysis.classify import classify
from api_sentinel.analysis.grouping import failure_record
from api_sentinel.contracts.results import Event
from api_sentinel.server.app import create_app
from api_sentinel.server.runs import Supervisor
from api_sentinel.server.services import Services
from tests.fixtures.mock_data import config
from tests.unit.server.test_supervisor import FakeProcess
from tests.unit.store.test_repository import DOC, configured, record, repository  # noqa: F401


class ReplayEngine:
    def __init__(self):
        self.calls = []

    def replay_cases(self, config, cases, document):
        self.calls.append((config, len(cases), document))
        return [
            item.model_copy(update={"response": item.response.model_copy(update={"status": 200})})
            for item in cases
        ]


@pytest.fixture
def live(repo):
    processes = {}
    engine = ReplayEngine()

    def spawn(_, run_id):
        process = processes[run_id] = FakeProcess()
        return process

    supervisor = Supervisor(
        repo, spawn=spawn, cancel_grace=0.01, terminate_grace=0.01, poll_interval=0.005
    )
    app = create_app(repo, supervisor, Services(repo, lambda: engine))
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client, processes, engine


def test_project_version_target_config_and_run_history(live, repo, monkeypatch):
    client, processes, _ = live
    assert client.get("/api/v1/projects").json() == []
    project = client.post("/api/v1/projects", json={"name": "Catalog"}).json()
    pid = project["id"]
    assert client.get(f"/api/v1/projects/{pid}").json() == project
    assert client.patch(f"/api/v1/projects/{pid}", json={"name": "Ops"}).json()["name"] == "Ops"
    body = {
        "name": "Catalog",
        "project_id": pid,
        "source_kind": "paste",
        "source": json.dumps(DOC),
        "label": "v1",
    }
    first = client.post("/api/v1/specs/import", json=body).json()
    sid = first["spec_id"]
    assert client.get(f"/api/v1/specs/{sid}").json()["name"] == "Catalog"
    assert client.get("/api/v1/specs", params={"project_id": pid}).json()[0]["id"] == sid
    updated = deepcopy(DOC)
    updated["paths"]["/items/{id}"]["get"]["summary"] = "Find an item"
    second = client.post(
        f"/api/v1/specs/{sid}/versions", json={**body, "source": json.dumps(updated), "label": "v2"}
    ).json()
    third = client.post(f"/api/v1/specs/{sid}/refresh").json()
    assert first["sha256"] != second["sha256"] == third["sha256"]
    assert [item["label"] for item in client.get(f"/api/v1/specs/{sid}/versions").json()] == [
        "v1",
        "v2",
        "v3",
    ]
    ops = client.get(f"/api/v1/specs/{sid}/versions/{second['id']}/operations").json()
    (op,) = ops
    assert op["summary"] == "Find an item" and op["tags"] == ["Items"]
    assert [item["name"] for item in op["parameters"]] == ["id", "include"]
    assert op["responses"]["200"]["content"]["application/json"]["schema"]["type"] == "object"
    assert client.post("/api/v1/specs/import", json={**body, "source": "{}"}).status_code == 422

    # The URL import route delegates to the lane A fetch boundary.
    from api_sentinel.server import ingestion

    monkeypatch.setattr(ingestion, "from_url", lambda url: DOC)
    remote = client.post(
        "/api/v1/specs/import",
        json={
            **body,
            "source_kind": "url",
            "source": "https://catalog.example.test/spec.yml",
        },
    )
    assert remote.json()["source_ref"] == "https://catalog.example.test/spec.yml"

    cfg = config.model_dump(mode="json", by_alias=True)
    cfg.update(project_id=pid, spec_version_id=first["id"])
    target = client.post("/api/v1/targets", json={**cfg["target"], "project_id": pid}).json()
    tid = target["id"]
    assert client.get(f"/api/v1/targets/{tid}").json() == target
    assert (
        client.put(
            f"/api/v1/targets/{tid}",
            json={**cfg["target"], "project_id": pid, "name": "Test fixture"},
        ).json()["name"]
        == "Test fixture"
    )
    assert client.get("/api/v1/targets", params={"project_id": pid}).json()[0]["id"] == tid
    assert client.delete(f"/api/v1/targets/{tid}").json()["id"] == tid
    saved = client.post("/api/v1/configs", json={"name": "Defaults", "config": cfg}).json()
    assert client.get("/api/v1/configs", params={"project_id": pid}).json() == [saved]
    assert client.delete(f"/api/v1/configs/{saved['id']}").status_code == 200
    run = client.post("/api/v1/runs", json=cfg).json()
    rid = run["id"]
    assert run["status"] == "running"
    assert client.delete(f"/api/v1/runs/{rid}").status_code == 409
    repo.finish_run(rid, "completed")
    processes[rid].done.set()
    assert client.delete(f"/api/v1/specs/{sid}/versions/{second['id']}").status_code == 200
    assert client.get("/api/v1/runs", params={"project_id": pid}).json()[0]["id"] == rid
    assert client.get(f"/api/v1/runs/{rid}").json()["status"] == "completed"
    assert client.delete(f"/api/v1/runs/{rid}").status_code == 200
    assert client.get(f"/api/v1/runs/{rid}").status_code == 404
    assert client.delete(f"/api/v1/projects/{pid}").status_code == 200
    assert client.get("/api/v1/projects").json() == []


def test_failure_analysis_exports_replay_comparison_and_sse(live, repo, monkeypatch):
    client, _, engine = live
    project, version, cfg = configured(repo)
    first = repo.create_run(cfg)
    second = repo.create_run(cfg)
    repo.mark_running(first.id)
    repo.mark_running(second.id)
    original = repo.save_case(record(first.id, "failed", response_status=500, failing=True))
    failure = repo.save_failure(
        failure_record(original, classify(original, "not_a_server_error"), "not_a_server_error", 42)
    )
    repo.save_case(record(second.id, "passing"))
    repo.append_event(first.id, "progress", {"done": 1})
    publisher = Thread(
        target=lambda: (
            repo.append_event(first.id, "progress", {"done": 2}),
            repo.finish_run(first.id, "completed"),
        )
    )

    real = repo.events

    def events(*args, **kwargs):
        items = real(*args, **kwargs)
        if not publisher.ident:
            publisher.start()
        return items

    monkeypatch.setattr(repo, "events", events)
    result = client.get(f"/api/v1/runs/{first.id}/events", headers={"Last-Event-ID": "1"})
    publisher.join()
    assert result.headers["content-type"].startswith("text/event-stream")
    frames = result.text.strip().split("\n\n")
    assert len(frames) == 3
    for index, frame in enumerate(frames, 2):
        fields = dict(line.split(": ", 1) for line in frame.splitlines())
        event = Event.model_validate_json(fields["data"])
        assert event.seq == index == int(fields["id"])
        assert event.type == fields["event"]
    assert "run_done" in frames[-1]
    assert not client.get(f"/api/v1/runs/{first.id}/events", headers={"Last-Event-ID": "4"}).text
    assert (
        client.get(f"/api/v1/runs/{first.id}/events", headers={"Last-Event-ID": "-1"}).status_code
        == 422
    )

    rid, fid, gid = first.id, failure.id, failure.group_id
    assert client.get(f"/api/v1/runs/{rid}/cases").json()[0]["id"] == original.id
    assert client.get(f"/api/v1/runs/{rid}/failures").json()[0]["id"] == fid
    assert client.get(f"/api/v1/runs/{rid}/coverage").json()["operations_tested"] == 1
    assert client.get(f"/api/v1/runs/{rid}/perf").json()["operations"][0]["n"] == 1
    assert client.get(f"/api/v1/failures/{fid}").json()["id"] == fid
    assert client.get("/api/v1/failures").json()[0]["id"] == fid
    assert client.get("/api/v1/groups").json()[0]["id"] == gid
    assert client.get(f"/api/v1/groups/{gid}").json()["occurrences"] == 1
    assert client.post(f"/api/v1/failures/{fid}/replay").json()["response"]["status"] == 200
    assert client.get(f"/api/v1/reports/{rid}").json()["run"]["id"] == rid
    for fmt in ("json", "curl", "pytest"):
        assert (
            client.get(f"/api/v1/failures/{fid}/export", params={"format": fmt}).json()["format"]
            == fmt
        )
    exported = client.get(f"/api/v1/failures/{fid}/export", params={"format": "json"}).json()
    assert json.loads(exported["content"])["specification"] == DOC
    for fmt in ("json", "curl", "pytest", "md", "html", "junit", "sarif", "csv"):
        assert (
            client.get(f"/api/v1/reports/{rid}/export", params={"format": fmt}).json()["format"]
            == fmt
        )
    repo.finish_run(second.id, "completed")
    body = {"project_id": project.id, "run_a": first.id, "run_b": second.id}
    comparison = client.post("/api/v1/compare", json=body).json()
    assert comparison["resolved"][0]["case_id"] == original.id
    assert client.get(f"/api/v1/compare/{comparison['id']}").json() == comparison
    assert client.get("/api/v1/compare", params={"project_id": project.id}).json() == [comparison]
    replay = client.post("/api/v1/compare", json={**body, "kind": "replay"})
    assert replay.status_code == 200
    assert [count for _, count, _ in engine.calls] == [1, 2, 1]
    assert client.get("/api/v1/settings").json()["retention_runs"] == 20
    assert (
        client.put("/api/v1/settings", json={"retention_runs": 1, "max_concurrent_runs": 2}).json()[
            "max_concurrent_runs"
        ]
        == 2
    )

    from api_sentinel.diff.oasdiff_runner import DiffError, binary
    from tests.unit.store.test_repository import version as save_version

    try:
        binary()
    except DiffError:
        return
    revised = deepcopy(DOC)
    revised["paths"].pop("/items/{id}")
    new = save_version(repo, project, revised, spec_id=version.spec_id, label="2")
    diff = client.post(
        "/api/v1/diffs",
        json={
            "project_id": project.id,
            "old_version_id": version.id,
            "new_version_id": new.id,
        },
    ).json()
    assert diff["changes"][0]["severity"] == "breaking"
    assert client.get(f"/api/v1/diffs/{diff['id']}").json() == diff
    assert client.get("/api/v1/diffs").json() == [diff]
