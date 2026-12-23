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
    updated["components"] = {"securitySchemes": {"Bearer": {"type": "http", "scheme": "bearer"}}}
    updated["security"] = [{"Bearer": []}]
    request_schema = {"type": "object", "properties": {"name": {"type": "string"}}}
    updated["paths"]["/items/{id}"]["post"] = {
        **updated["paths"]["/items/{id}"]["get"],
        "operationId": "updateItem",
        "security": [],
        "requestBody": {"content": {"application/json": {"schema": request_schema}}},
    }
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
    assert len(ops) == 2
    op = next(item for item in ops if item["method"] == "GET")
    override = next(item for item in ops if item["method"] == "POST")
    assert op["path"] == override["path"] == "/items/{id}"
    assert op["security"] == [{"Bearer": []}]
    assert override["security"] == []
    assert override["request"]["content"]["application/json"]["schema"] == request_schema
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
    cfg.update(project_id=pid, spec_version_id=second["id"])
    cfg["selection"] = {
        "operation_ids": ["updateItem"],
        "tags": ["Items"],
        "methods": ["POST"],
        "path_glob": "/items/*",
        "exclude": ["catalog"],
    }
    cfg["target"]["allowed_methods"] = ["GET", "POST"]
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
    assert run["config"]["selection"] == cfg["selection"]
    assert repo.run(rid).config.selection.model_dump(mode="json") == cfg["selection"]
    assert client.delete(f"/api/v1/runs/{rid}").status_code == 409
    repo.finish_run(rid, "completed")
    processes[rid].done.set()
    assert client.delete(f"/api/v1/specs/{sid}/versions/{first['id']}").status_code == 200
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

    from tests.unit.store.test_repository import version as save_version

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
    unrelated_version = save_version(repo, project, DOC, label="unrelated")
    unrelated = repo.create_run(cfg.model_copy(update={"spec_version_id": unrelated_version.id}))
    repo.finish_run(unrelated.id, "completed")
    for kind in ("json", "html", "md"):
        content = client.get(f"/api/v1/reports/{rid}/export", params={"format": kind}).json()[
            "content"
        ]
        other = client.get(
            f"/api/v1/reports/{unrelated.id}/export", params={"format": kind}
        ).json()["content"]
        if kind == "json":
            data = json.loads(content)
            assert {item["id"] for item in data["comparisons"]} == {
                comparison["id"],
                replay.json()["id"],
            }
            assert data["spec_diffs"] == [diff]
            assert "comparisons" not in json.loads(other) and "spec_diffs" not in json.loads(other)
        else:
            for section in (
                "Regression comparisons",
                "Resolved (1)",
                "Specification changes",
                "oasdiff",
            ):
                assert section in content
            assert "Regression comparisons" not in other and "Specification changes" not in other
            if kind == "html":
                assert "<script" not in content and "<details>" in content


def test_api_regression_options_control_replay_corpus_retention_and_latency(
    live, repo, monkeypatch
):
    from sqlalchemy import func, select

    from api_sentinel.store.models import CaseRecord

    client, processes, engine = live
    project, _, cfg = configured(repo)

    def replay(config, cases, document):
        engine.calls.append(len(cases))
        elapsed = 10 if config.target.name == "baseline" else 14
        return [case.model_copy(update={"elapsed_ms": elapsed}) for case in cases]

    monkeypatch.setattr(engine, "replay_cases", replay)

    def submit(name, threshold):
        body = cfg.model_dump(mode="json")
        body["target"]["name"] = name
        body["strategies"]["positive"]["options"]["regression"] = {
            "corpus_per_op": 20,
            "relative_latency_threshold": threshold,
        }
        response = client.post("/api/v1/runs", json=body)
        assert response.status_code == 200, response.text
        run = response.json()
        assert run["status"] == "running"
        assert run["config"]["strategies"] == body["strategies"]
        rid = run["id"]
        supervisor = client.app.state.supervisor
        with supervisor.lock:
            monitor = supervisor.workers[rid].thread
        assert monitor is not None
        for i in range(25):
            case = record(rid, f"{rid}-{i}")
            case.elapsed_ms = 10
            repo.save_case(case)
        repo.finish_run(rid, "completed")
        processes[rid].done.set()
        monitor.join(timeout=3)
        assert not monitor.is_alive()
        return rid

    old = submit("baseline", 0.25)
    high = submit("current", 0.5)
    low = submit("current", 0.2)
    with repo.session() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(CaseRecord)
                .where(CaseRecord.run_id == old, CaseRecord.in_corpus)
            )
            == 20
        )
    for rid, expected in ((high, False), (low, True)):
        response = client.post(
            "/api/v1/compare",
            json={"project_id": project.id, "run_a": old, "run_b": rid, "kind": "replay"},
        )
        assert response.status_code == 200, response.text
        assert bool(response.json()["latency_changed"]) is expected
        assert not response.json()["insufficient_samples"]
    assert engine.calls == [40, 20, 40, 20]


def test_typed_gc_preserves_summary_and_corpus(repo):
    with TestClient(create_app(repo), base_url="http://127.0.0.1/api/v1/") as client:
        assert client.put("settings", json={"retention_runs": 1}).is_success
        _, _, cfg = configured(repo)
        old = repo.create_run(cfg).id
        repo.mark_running(old)
        for i in range(30):
            repo.save_case(record(old, str(i)))
        repo.finish_run(old, "completed")
        recent = repo.create_run(cfg).id
        repo.finish_run(recent, "completed")
        assert client.post("settings/gc").json() == {"cases_removed": 5}
        assert len(repo.cases(old)) == 25 and repo.run(old).cases == 30
        assert client.post("settings/gc").json() == {"cases_removed": 0}
