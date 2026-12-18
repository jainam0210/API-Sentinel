import os
import sqlite3
from pathlib import Path

from sqlalchemy import URL, Engine, create_engine, event


def database() -> Engine:
    path = Path(
        os.getenv("API_SENTINEL_DB", "~/.local/share/api-sentinel/sentinel.db")
    ).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(URL.create("sqlite", database=str(path)), hide_parameters=True)

    @event.listens_for(engine, "connect")
    def configure(connection: sqlite3.Connection, record: object) -> None:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")

    return engine
