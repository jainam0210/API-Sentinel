from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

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
