from alembic import context
from sqlalchemy import Connection

from api_sentinel.store.database import database
from api_sentinel.store.models import Base


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is None:
    engine = database()
    try:
        with engine.connect() as owned:
            migrate(owned)
    finally:
        engine.dispose()
else:
    migrate(connection)
