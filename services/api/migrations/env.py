"""Alembic environment: the same settings and metadata as the application."""

import os
from typing import Any, Literal

from alembic import context
from sqlalchemy import create_engine

from filamentry.core.database import Base, UtcDateTime
from filamentry.core.idempotency import IdempotencyRecord
from filamentry.core.jobs import Job
from filamentry.core.settings import get_settings
from filamentry.modules import MODEL_MODULES

# Imported for their side effect: every table registers itself in Base.metadata.
_REGISTERED = (IdempotencyRecord, Job, *MODEL_MODULES)

# Two migrators at once (a restart during an upgrade) must run one after the other.
_MIGRATION_LOCK = 7_302_025


def render_item(kind: str, item: Any, _: Any) -> str | Literal[False]:
    """Migrations use plain column types, so they keep working when application code moves."""
    if kind == "type" and isinstance(item, UtcDateTime):
        return "sa.DateTime(timezone=True)"

    return False


def run_migrations_offline() -> None:
    context.configure(dialect_name="postgresql", target_metadata=Base.metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = os.environ.get("ALEMBIC_DATABASE_URL") or get_settings().database_url.get_secret_value()
    engine = create_engine(url)

    with engine.connect() as connection:
        context.configure(
            connection=connection, target_metadata=Base.metadata, render_item=render_item
        )

        with context.begin_transaction():
            connection.exec_driver_sql(f"SELECT pg_advisory_xact_lock({_MIGRATION_LOCK})")
            context.run_migrations()

    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
