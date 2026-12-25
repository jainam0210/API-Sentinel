from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select

from api_sentinel.analysis.classify import classify
from api_sentinel.analysis.grouping import failure_record
from api_sentinel.contracts.api import Settings, SpecImport
from api_sentinel.contracts.config import AuthConfig
from api_sentinel.contracts.results import CheckResult
from api_sentinel.security.redact import MASK, credential_scope
from api_sentinel.server.ingestion import registry
from api_sentinel.store import models
from api_sentinel.store.capture import BODY_BYTES
from api_sentinel.store.repo import Conflict, Missing, Repository
from api_sentinel.store.retention import collect
from tests.fixtures.mock_data import case, config

DOC = {
    "openapi": "3.0.3",
    "info": {"title": "Catalog", "version": "one"},
    "paths": {
        "/items/{id}": {
            "parameters": [
                {"in": "path", "name": "id", "required": True, "schema": {"type": "integer"}}
            ],
            "get": {
                "operationId": "catalog",
                "tags": ["Items"],
                "summary": "Read an item",
                "parameters": [{"in": "query", "name": "include", "schema": {"type": "string"}}],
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
            },
        },
    },
}


@pytest.fixture(name="repo")
def repository(tmp_path, monkeypatch):
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "repo.db"))
    repository = Repository.open()
    try:
        yield repository
    finally:
        repository.engine.dispose()


def version(repo, project, doc=DOC, spec_id=None, label="one"):
    return repo.add_version(
        SpecImport(
            project_id=project.id, name="Catalog", label=label, source_kind="paste", source=""
        ),
        doc,
        registry(doc),
        "paste",
        spec_id=spec_id,
    )


def configured(repo, name="project"):
    project = repo.create_project(name)
    spec = version(repo, project)
    return (
        project,
        spec,
        config.model_copy(update={"project_id": project.id, "spec_version_id": spec.id}),
    )


def record(run_id, case_id, *, response_status=200, failing=False):
    return case.model_copy(
        update={
            "id": case_id,
            "run_id": run_id,
            "operation_id": "catalog",
            "response": case.response.model_copy(update={"status": response_status}),
            "checks": [
                CheckResult(name="not_a_server_error", result="fail" if failing else "pass")
            ],
            "request": case.request.model_copy(
                update={
                    "path_template": "/items/{id}",
                    "path": {"id": 1},
                    "query": {"include": "summary"},
                }
            ),
            "sequence_id": None,
            "step_index": None,
        }
    )


def test_grouping_is_project_scoped_transactional_and_survives_retention(repo):
    project, spec, configuration = configured(repo)
    _, _, outside = configured(repo, "other")
    runs = [
        repo.create_run(cfg, identifier=identifier)
        for cfg, identifier in [
            (configuration, "first"),
            (configuration, "last"),
            (outside, "elsewhere"),
        ]
    ]
    jobs = []
    for run in runs:
        for i in range(3):
            original = repo.save_case(
                record(run.id, f"{run.id}-{i}", response_status=500, failing=True)
            )
            jobs.append(
                failure_record(
                    original,
                    classify(original, "not_a_server_error"),
                    "not_a_server_error",
                    42,
                    schema_path=f"/items/{i}/name",
                    message=f"unexpected value {i}",
                )
            )
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(repo.save_failure, reversed(jobs)))
    repo.save_failure(jobs[0])
    (group,) = repo.groups(project.id)
    assert (group.first_seen_run, group.last_seen_run, group.occurrences) == ("first", "last", 6)
    assert repo.group(group.id).representative_failure_id in {item.id for item in jobs[3:6]}
    assert len(repo.groups(None)) == 2

    for i in range(40):
        repo.save_case(record("first", f"passing-{i}"))
    repo.record_link("first", "catalog", "explicit:next")
    for run in runs:
        repo.finish_run(run.id, "completed")
    expected_perf, expected_coverage = repo.performance("first"), repo.coverage("first")
    assert collect(repo, 1).cases_removed == 15
    assert collect(repo, 1).cases_removed == 0
    assert len(repo.cases("first")) == 28
    assert len(repo.failures(run_id="first")) == 3
    assert repo.run("first").cases == 43
    assert repo.performance("first") == expected_perf
    assert repo.coverage("first") == expected_coverage
    assert expected_coverage.operations[0].links_exercised == ["explicit:next"]
    assert repo.operations(spec.id, spec_id=spec.spec_id)[0].coverage == 1
    assert repo.operations(spec.id, spec_id=spec.spec_id)[0].failure_count == 6
    repo.delete_run("last")
    assert repo.group(group.id).last_seen_run == "first"
    assert repo.group(group.id).occurrences == 3
    repo.delete_run("first")
    with pytest.raises(Missing):
        repo.group(group.id)


def test_cascades_and_version_used_by_history(repo):
    project, first, configuration = configured(repo)
    second = version(repo, project, spec_id=first.spec_id, label="two")
    assert first.sha256 == second.sha256
    assert repo.document(first.id) == DOC
    run = repo.create_run(configuration)
    with pytest.raises(Conflict, match="active"):
        repo.delete_project(project.id)
    repo.finish_run(run.id, "completed")
    with pytest.raises(Conflict, match="reference"):
        repo.delete_version(first.spec_id, first.id)
    repo.delete_version(first.spec_id, second.id)
    assert repo.run(run.id).id == run.id
    repo.delete_project(project.id)
    assert repo.projects() == []
    assert repo.runs(None) == []
    with repo.session() as db:
        assert list(db.scalars(select(models.Target))) == []


def test_case_redacts_before_capping_both_bodies(repo):
    import json

    _, _, run_config = configured(repo)
    run = repo.create_run(run_config)
    unique = "plant-case-canary"
    original = record(run.id, "payload")
    large_body = {"password": unique, "text": ('🙂"') * 70_000}
    original.request.body = large_body
    original.response.body = large_body
    original.request.headers = {"X-Private-Custom": unique, "Authorization": unique}
    with credential_scope(values=[unique], headers=["X-Private-Custom"]):
        stored = repo.save_case(original)
        assert repo.save_case(original) == stored
    assert stored.request.headers == {"X-Private-Custom": MASK, "Authorization": MASK}
    assert stored == repo.cases(run.id)[0]
    assert stored.request.body_truncated and stored.response.body_truncated
    for body in (stored.request.body, stored.response.body):
        assert len(json.dumps(body, ensure_ascii=False).encode()) <= BODY_BYTES
        assert unique not in body
        assert MASK in body


def test_case_and_failure_keep_their_time_in_utc(repo):
    from datetime import datetime, timedelta, timezone

    _, _, run_config = configured(repo)
    run = repo.create_run(run_config)
    moment = datetime(2026, 12, 1, 10, 30, 5, 250000, tzinfo=timezone(timedelta(hours=2)))
    original = record(run.id, "timed", response_status=500, failing=True)
    original.timestamp = moment
    # A short credential made of digits must not mask the time.
    with credential_scope(values=["2026"]):
        stored = repo.save_case(original)
    finding = classify(stored, "not_a_server_error")
    saved = repo.save_failure(failure_record(stored, finding, "not_a_server_error", 42))
    for found in (repo.cases(run.id)[0], repo.failure(saved.id), repo.failures(run_id=run.id)[0]):
        assert found.timestamp == moment
        assert found.timestamp.utcoffset() == timedelta(0)
    assert repo.save_failure(saved) == saved
    untimed = repo.save_case(record(run.id, "untimed"))
    assert repo.cases(run.id)[-1].timestamp is None is untimed.timestamp


def test_a_header_name_never_masks_a_stored_record_field(repo):
    """I-35. The header's value is masked. Fields of the same name are not."""
    _, _, run_config = configured(repo)
    names = ["Method", "Status", "Total", "Name", "Explanation", "Seed"]
    run_config.auth = AuthConfig(kind="headers", values=dict.fromkeys(names, "session:local"))
    run = repo.create_run(run_config)
    original = record(run.id, "named", response_status=500, failing=True)
    original.request.headers = dict.fromkeys(names, "header-value-canary")
    stored = repo.save_case(original)
    assert stored.request.headers == dict.fromkeys(names, MASK)
    assert stored == repo.cases(run.id)[0]
    assert stored.request.method == original.request.method
    assert stored.response.status == 500
    assert stored.checks == original.checks
    finding = classify(stored, "not_a_server_error")
    failed = failure_record(stored, finding, "not_a_server_error", 42)
    saved = repo.save_failure(failed)
    assert (saved.seed, saved.explanation) == (42, failed.explanation)
    # Saving the same failure again is not a conflict.
    assert repo.save_failure(failed) == saved


def test_schema_redaction_preserves_field_types(repo):
    _, _, _ = configured(repo)
    project = repo.create_project("schemas")
    doc = {
        **DOC,
        "components": {
            "schemas": {
                "Session": {
                    "type": "object",
                    "properties": {"token": {"type": "string", "example": "unlisted-secret-value"}},
                }
            }
        },
    }
    result = version(repo, project, doc)
    field = repo.document(result.id)["components"]["schemas"]["Session"]["properties"]["token"]
    assert field == {"type": "string", "example": MASK}


def test_persistent_settings(repo):
    assert repo.settings().retention_runs == 20
    assert repo.settings().max_concurrent_runs == 1
    expected = Settings(retention_runs=2, max_concurrent_runs=2)
    repo.settings(expected)
    other = Repository.open()
    try:
        assert other.settings() == expected
    finally:
        other.engine.dispose()


def test_upgrade_existing_0001_database(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    from api_sentinel.store.database import database

    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "previous.db"))
    command.upgrade(Config("alembic.ini"), "0001")
    engine = database()
    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO project VALUES ('existing', 'Kept', '2026-01-01')")
        conn.exec_driver_sql(
            "INSERT INTO target VALUES ('saved', 'existing', 'Local', 'http://127.0.0.1',"
            " 'local', 'fixture', '2026-01-01T00:00:00', 0, '[\"GET\"]', '[]')"
        )
    engine.dispose()

    upgraded = Repository.open()
    try:
        assert upgraded.project("existing").name == "Kept"
        assert upgraded.target("saved").allowed_methods == ["GET"]
        assert upgraded.settings().retention_runs == 20
        with upgraded.engine.connect() as conn:
            assert (
                conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == "0006"
            )
            assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
    finally:
        upgraded.engine.dispose()


def test_timestamps_survive_storage_and_upgrade_leaves_old_rows_unknown(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from api_sentinel.store.database import database

    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "timed.db"))
    command.upgrade(Config("alembic.ini"), "0002")
    engine = database()
    assert "timestamp" not in {c["name"] for c in inspect(engine).get_columns("failure")}
    command.upgrade(Config("alembic.ini"), "head")
    for table in ("case_record", "failure"):
        assert "timestamp" in {c["name"] for c in inspect(engine).get_columns(table)}
    command.downgrade(Config("alembic.ini"), "0002")
    assert "timestamp" not in {c["name"] for c in inspect(engine).get_columns("case_record")}
    engine.dispose()


def test_urlencoded_and_raw_multipart_captures_redact_form_credentials():
    from api_sentinel.store.capture import safe_case

    source = record("fixture", "form")
    source.request.content_type = "application/x-www-form-urlencoded; charset=utf-8"
    source.request.body = "catalog=books&pass%77ord=uncatalogued&notes=plain%2Dcanary"
    with credential_scope(values=["plain-canary"]):
        result = safe_case(source)
    assert result.request.body == "catalog=books&password=%5BREDACTED%5D&notes=%5BREDACTED%5D"
    source.request.content_type = "multipart/form-data; boundary=fixture"
    source.request.body = (
        'fixture\r\nContent-Disposition: form-data; name="password"\r\n\r\nuncatalogued'
    )
    result = safe_case(source)
    assert result.request.body == MASK
    assert result.request.body_truncated


def test_group_representative_is_the_latest_runs_first_observation(repo):
    """Later observations, often from a sequence that changed data, do not take its place."""
    _, _, configuration = configured(repo)
    saved = []
    for run_id in ("older", "newer"):
        run = repo.create_run(configuration, identifier=run_id)
        for i in range(3):
            original = repo.save_case(
                record(run.id, f"{run.id}-{i}", response_status=500, failing=True)
            )
            item = failure_record(
                original,
                classify(original, "not_a_server_error"),
                "not_a_server_error",
                42,
                message="same",
            )
            saved.append(repo.save_failure(item))
    (group,) = repo.groups(configuration.project_id)
    assert group.representative_failure_id == saved[3].id
