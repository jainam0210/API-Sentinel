import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import event
from sqlalchemy.orm import Session

from api_sentinel.contracts import RunConfig
from api_sentinel.store import models as m
from api_sentinel.store.database import database
from tests.fixtures.mock_data import config

CANARY = "sentinel_private_6A8BF51C"
AUTH = {"kind": "bearer", "values": {"token": "env:MY_TOKEN"}}
RAW = {"kind": "bearer", "values": {"token": CANARY}}
NOW = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture(params=["migration", "metadata"])
def db(request, tmp_path, monkeypatch):
    path = tmp_path / "store.db"
    monkeypatch.setenv("API_SENTINEL_DB", str(path))
    engine = database()
    if request.param == "migration":
        command.upgrade(Config("alembic.ini"), "head")
    else:
        m.Base.metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(m.Project.__table__.insert(), {"id": "p", "name": "test", "created_at": NOW})
        conn.execute(m.Spec.__table__.insert(), {"id": "s", "name": "test", "project_id": "p"})
        conn.execute(
            m.SpecVersion.__table__.insert(),
            {
                "id": "v",
                "spec_id": "s",
                "label": "v1",
                "sha256": "a" * 64,
                "source_kind": "paste",
                "source_ref": "",
                "raw_json": b"{}",
                "openapi_version": "3.1.0",
                "imported_at": NOW,
                "unsupported_json": [],
            },
        )
        conn.execute(
            m.Target.__table__.insert(),
            {
                "id": "t",
                "project_id": "p",
                "name": "test",
                "base_url": "http://localhost",
                "env_kind": "local",
                "authorized_by": "test",
                "authorized_at": NOW,
                "allow_private": False,
                "allowed_methods": ["GET"],
                "extra_allowed_hosts": [],
            },
        )
    yield engine, path
    engine.dispose()


def snapshot(auth=AUTH):
    return config.model_dump(mode="json") | {"auth": auth}


def record(model, auth):
    if model is m.AuthRef:
        return model(id="a", project_id="p", kind="bearer", config_json=auth)
    if model is m.RunConfig:
        return model(id="cfg", project_id="p", name="saved", config_json=snapshot(auth))
    return model(
        id="r",
        project_id="p",
        spec_version_id="v",
        target_id="t",
        seed=42,
        status="queued",
        versions_json={},
        env_json={},
        stats_json={},
        cancel_requested=False,
        config_json=snapshot(auth),
    )


@pytest.mark.parametrize("model", [m.AuthRef, m.RunConfig, m.Run])
def test_orm_boundary(db, model):
    engine, _ = db
    writes = []

    @event.listens_for(engine, "before_cursor_execute")
    def track(conn, cursor, statement, params, context, many):
        if statement.startswith(("INSERT", "UPDATE")):
            writes.append(statement)

    with Session(engine) as session:
        session.add(record(model, RAW))
        with pytest.raises(ValueError):
            session.commit()
        assert not writes
        session.rollback()
        valid = record(model, AUTH)
        key = valid.id
        session.add(valid)
        session.commit()
    with Session(engine) as session:
        row = session.get(model, key)
        auth = row.config_json if model is m.AuthRef else row.config_json["auth"]
        assert auth["values"] == AUTH["values"]
        row.config_json = record(model, RAW).config_json
        writes.clear()
        with pytest.raises(ValueError):
            session.commit()
        assert not writes
        session.rollback()
        if model is m.AuthRef:
            row.kind = "basic"
            with pytest.raises(ValueError):
                session.commit()
            assert not writes
            session.rollback()
        row.config_json = record(
            model, {"kind": "bearer", "values": {"token": "session:abc-1"}}
        ).config_json
        session.commit()
    with Session(engine) as session:
        assert "session:abc-1" in json.dumps(session.get(model, key).config_json)


@pytest.mark.parametrize("model", [m.RunConfig, m.Run])
def test_strategy_probe(db, model):
    engine, _ = db
    row = record(model, AUTH)
    row.config_json["strategies"]["positive"]["options"] = {"password": CANARY}
    with Session(engine) as session:
        session.add(row)
        with pytest.raises(ValueError):
            session.commit()
    with pytest.raises(ValidationError):
        RunConfig.model_validate(row.config_json)


@pytest.mark.parametrize("model", [m.AuthRef, m.RunConfig, m.Run])
def test_direct_sql(db, model):
    _, path = db
    table = model.__tablename__
    row = record(model, AUTH)
    columns = {k: v for k, v in vars(row).items() if not k.startswith("_")}
    for k, v in columns.items():
        if isinstance(v, dict):
            columns[k] = json.dumps(v)
    insert = (
        f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join(':' + k for k in columns)})"
    )
    invalid = ["{", "null", "[]"]
    for bad in [
        RAW,
        AUTH | {"extra": CANARY},
        AUTH | {"kind": "unknown"},
        AUTH | {"values": []},
        AUTH | {"values": {}},
        AUTH | {"scopes": [1]},
        AUTH | {"location": "other"},
        AUTH | {"token_url": "https://user:pass@localhost/token"},
        AUTH | {"name": {}},
        AUTH | {"kind": "api_key"},
        AUTH | {"kind": "oauth2_cc"},
        *[
            {"kind": "bearer", "values": {"token": x}}
            for x in (
                "env:9BAD",
                "env:",
                "env:OK!",
                "session:",
                "session:a/b",
                "env:OK\x00x",
                None,
                42,
                {},
                [],
            )
        ],
    ]:
        invalid.append(json.dumps(bad if model is m.AuthRef else snapshot(bad)))
    if model is m.AuthRef:
        invalid.extend(
            [
                json.dumps(AUTH | {"kind": "basic"}),
                '{"kind":"bearer","values":{"a":"env:A"},"values":{"a":"raw"}}',
            ]
        )
    else:
        invalid.append(
            json.dumps(
                snapshot()
                | {"strategies": {"positive": {"options": {"nested": [{"password": CANARY}]}}}}
            )
        )
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("PRAGMA foreign_keys=ON")
        for payload in invalid:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(insert, columns | {"config_json": payload})
        conn.execute(insert, columns)
        if model is m.AuthRef:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("UPDATE auth_ref SET kind='basic'")
        for payload in invalid:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(f"UPDATE {table} SET config_json=?", (payload,))
        updated = columns["config_json"].replace("env:MY_TOKEN", "session:id_2")
        conn.execute(f"UPDATE {table} SET config_json=?", (updated,))
        assert conn.execute(f"SELECT config_json FROM {table}").fetchone() == (updated,)
        conn.commit()
        assert CANARY.encode() not in path.with_name(path.name + "-wal").read_bytes()
        assert CANARY.encode() not in path.read_bytes()


def test_canary_surfaces(db, caplog):
    import logging

    from api_sentinel.reports.render import failure_export, report_export
    from api_sentinel.reports.reproduction import build
    from api_sentinel.security.redact import MASK, credential_scope
    from api_sentinel.store.repo import Repository
    from tests.fixtures import mock_data

    engine, path = db
    caplog.set_level(logging.INFO, logger="sqlalchemy.engine")
    raw = {
        "headers": {
            "Authorization": "Bearer " + CANARY,
            "Cookie": CANARY,
            "set-Cookie": CANARY,
            "X-Api-Key": CANARY,
            "X-Custom-Auth": "unlisted-private-header",
        },
        "nested": [
            {"clientSecret": CANARY, "api_key": CANARY, "PaSSword": CANARY, "accessToken": CANARY}
        ],
        "message": "logged " + CANARY,
        "body": json.dumps({"password": "hidden-body-value"}),
        "token": "env:VAR",
        "cookie": "session:abc-123",
    }
    from api_sentinel.contracts import AuthConfig

    auth = AuthConfig(kind="headers", values={"X-Custom-Auth": "session:custom"})
    with credential_scope(values=[CANARY], headers=auth.credential_names()):
        with Session(engine) as session:
            for model in (m.AuthRef, m.RunConfig, m.Run):
                session.add(record(model, RAW))
                with pytest.raises(ValueError) as exc:
                    session.commit()
                assert CANARY not in str(exc.value)
                session.rollback()
            session.add(record(m.Run, auth.model_dump(mode="json")))
            session.flush()
            session.add(m.Event(run_id="r", seq=1, ts=NOW, type="progress", payload_json=raw))
            session.add(
                m.CaseRecord(
                    id="c",
                    run_id="r",
                    operation_id="books",
                    phase="positive",
                    kind="positive",
                    request_json=raw,
                    response_json=raw,
                    checks_json=[raw],
                    elapsed_ms=1,
                    in_corpus=False,
                )
            )
            session.add(
                m.Comparison(
                    id="cmp",
                    project_id="p",
                    run_a="r",
                    run_b="r",
                    kind="compare",
                    result_json=raw,
                    created_at=NOW,
                )
            )
            session.get(m.SpecVersion, "v").raw_json = json.dumps(raw).encode()
            session.commit()

        with Session(engine) as session:
            case = session.get(m.CaseRecord, "c")
            for stored in (
                case.request_json,
                case.response_json,
                case.checks_json[0],
                session.get(m.Event, ("r", 1)).payload_json,
                session.get(m.Comparison, "cmp").result_json,
                json.loads(session.get(m.SpecVersion, "v").raw_json),
            ):
                assert stored["token"] == stored["cookie"] == MASK
                assert stored["message"] == "logged " + MASK
                assert set(stored["headers"].values()) == {MASK}
                assert set(stored["nested"][0].values()) == {MASK}
                assert json.loads(stored["body"])["password"] == MASK

        report = mock_data.report.model_copy(deep=True)
        report.failures[0].explanation = raw["message"]
        case = mock_data.case.model_copy(deep=True)
        case.request.headers = raw["headers"]
        case.request.body = raw["body"]
        example = build(
            report.failures[0],
            case,
            None,
            str(config.target.base_url),
            auth,
        )
        for fmt in mock_data.exports:
            result = report_export(report, fmt, cases=[example])
            assert CANARY not in result.content
            assert "unlisted-private-header" not in result.content
            assert "hidden-body-value" not in result.content
        for fmt in mock_data.failure_exports:
            result = failure_export(example, fmt)
            assert CANARY not in result.content
            assert "unlisted-private-header" not in result.content
            assert "hidden-body-value" not in result.content

        batch, _ = Repository(engine).events("r", 0)
        frame = batch[0].model_dump_json()
        assert CANARY not in frame and MASK in frame

    wal = path.with_name(path.name + "-wal")
    assert wal.stat().st_size > 0
    for output in (path.read_bytes(), wal.read_bytes(), caplog.text.encode()):
        for secret in (CANARY, "unlisted-private-header", "hidden-body-value"):
            assert secret.encode() not in output
    engine.dispose()
    assert CANARY.encode() not in path.read_bytes()


@pytest.mark.parametrize(
    "name",
    [
        "authorization",
        "Cookie",
        "SET-cookie",
        "X-API-Key",
        "newPassword",
        "apiKey",
        "api-Key",
        "token",
        "client_SECRET",
        "Custom-Auth",
    ],
)
def test_nested_option(name):
    doc = snapshot({"kind": "headers", "values": {"custom-auth": "env:VALUE"}})
    nested = {name: CANARY}
    doc["strategies"]["negative"]["options"] = {"list": [{"another": nested}]}
    with pytest.raises(ValidationError):
        RunConfig.model_validate(doc)
    nested[name] = "env:VALUE"
    with pytest.raises(ValidationError):
        RunConfig.model_validate(doc)


def test_nested_mutated_config_is_validated_before_sql(db):
    from api_sentinel.contracts import AuthConfig

    engine, _ = db
    auth = AuthConfig.model_validate(AUTH)
    auth.values["token"] = CANARY
    writes = []

    @event.listens_for(engine, "before_cursor_execute")
    def track(conn, cursor, statement, params, context, many):
        if statement.startswith("INSERT"):
            writes.append(statement)

    with Session(engine) as session:
        session.add(record(m.Run, auth))
        with pytest.raises(ValueError):
            session.commit()
    assert not writes


def test_all_auth_kinds(db):
    engine, _ = db
    for auth in [
        {"kind": "none"},
        AUTH,
        {"kind": "api_key", "values": {"key": "env:KEY"}, "location": "query", "name": "key"},
        {"kind": "headers", "values": {"X-Custom": "session:abc"}},
        {"kind": "basic", "values": {"username": "env:USER", "password": "session:pw"}},
        {
            "kind": "oauth2_cc",
            "token_url": "https://auth.example.org/token",
            "scopes": ["read"],
            "values": {"client_id": "env:CLIENT", "client_secret": "session:secret"},
        },
    ]:
        with Session(engine) as session:
            session.add(
                m.AuthRef(id=auth["kind"], project_id="p", kind=auth["kind"], config_json=auth)
            )
            snapshot_data = snapshot(auth)
            snapshot_data["target"]["extra_allowed_hosts"] = ["auth.example.org"]
            session.add(
                m.RunConfig(id=auth["kind"], project_id="p", name="test", config_json=snapshot_data)
            )
            session.commit()
        with Session(engine) as session:
            saved = session.get(m.AuthRef, auth["kind"]).config_json
            assert saved["kind"] == auth["kind"]
            assert saved["values"] == auth.get("values", {})
            assert saved == session.get(m.RunConfig, auth["kind"]).config_json["auth"]
