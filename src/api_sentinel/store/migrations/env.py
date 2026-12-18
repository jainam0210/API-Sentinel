from alembic import context

from api_sentinel.store.database import database
from api_sentinel.store.models import Base

with database().connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
