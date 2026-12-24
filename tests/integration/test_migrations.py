import json
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from api_sentinel.store.database import database
from api_sentinel.store.models import Base


def test_round_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "app.db"))
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    engine = database()
    assert set(inspect(engine).get_table_names()) == set(Base.metadata.tables) | {"alembic_version"}
    command.check(cfg)
    with engine.connect() as conn:
        assert conn.exec_driver_sql("pragma journal_mode").scalar() == "wal"
        assert conn.exec_driver_sql("pragma foreign_keys").scalar() == 1
    command.downgrade(cfg, "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]
    engine.dispose()


def test_only_custom_headers_may_state_secrecy_in_the_database(tmp_path, monkeypatch):
    """Revision 0004 widens the guards. A plain SQLite client meets the same rule."""
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "flags.db"))
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    engine = database()
    flagged = {"ref": "env:TENANT", "secret": False}

    def insert(kind, values):
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO auth_ref (id, project_id, kind, config_json) VALUES (?, 'p', ?, ?)",
                (uuid4().hex, kind, json.dumps({"kind": kind, "values": values})),
            )

    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO project VALUES ('p', 'Flags', '2027-01-01')")
    insert("headers", {"X-Tenant": flagged, "X-Key": "env:KEY"})
    for kind, values in (
        ("bearer", {"token": flagged}),
        ("headers", {"X-Tenant": {"ref": "plaintext"}}),
        ("headers", {"X-Tenant": {"ref": "env:A", "secret": "no"}}),
        ("headers", {"X-Tenant": {"ref": "env:A", "extra": 1}}),
        ("headers", {"X-Tenant": {"secret": False}}),
    ):
        with pytest.raises(IntegrityError, match="invalid auth configuration"):
            insert(kind, values)
    command.downgrade(cfg, "0003")
    with pytest.raises(IntegrityError, match="invalid auth configuration"):
        insert("headers", {"X-Tenant": flagged})
    engine.dispose()


def test_a_run_label_is_accepted_by_the_database_from_revision_0005(tmp_path, monkeypatch):
    monkeypatch.setenv("API_SENTINEL_DB", str(tmp_path / "labels.db"))
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    engine = database()

    def insert(key):
        with engine.begin() as conn:
            conn.exec_driver_sql(
                "INSERT INTO run_config (id, project_id, name, config_json) VALUES (?, 'p', 'n', ?)",
                (uuid4().hex, json.dumps({key: "after fix 42"})),
            )

    with engine.begin() as conn:
        conn.exec_driver_sql("INSERT INTO project VALUES ('p', 'Labels', '2027-01-01')")
    insert("label")
    with pytest.raises(IntegrityError, match="invalid run configuration"):
        insert("nickname")
    command.downgrade(cfg, "0004")
    with pytest.raises(IntegrityError, match="invalid run configuration"):
        insert("label")
    assert "minimization_reason" not in {
        column["name"] for column in inspect(engine).get_columns("failure")
    }
    engine.dispose()
