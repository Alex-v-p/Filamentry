"""SQLAlchemy setup: the declarative base, shared column types and the unit of work."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from typing import Annotated, Any
from uuid import UUID

from fastapi import Depends
from sqlalchemy import DateTime, Dialect, Engine, MetaData, Numeric, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    declared_attr,
    mapped_column,
    sessionmaker,
)
from sqlalchemy.pool import NullPool
from sqlalchemy.types import TypeDecorator

from filamentry.core.clock import utc_now
from filamentry.core.errors import ChangedElsewhereError
from filamentry.core.ids import new_id
from filamentry.core.outages import CommitUnansweredError, is_database_outage
from filamentry.core.quantities import GRAM_DIGITS, GRAM_PLACES
from filamentry.core.settings import get_settings

# A page waits 15 s for an answer, so a database that is gone has to be noticed well before that.
CONNECT_TIMEOUT_S = 5
# The same for a request that waits for a free connection while all of them are in use.
POOL_TIMEOUT_S = 5


class UtcDateTime(TypeDecorator[datetime]):
    """``timestamptz`` that refuses naive values and always returns UTC."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Naive datetime: instants need a timezone.")

        return value.astimezone(UTC)

    def process_result_value(self, value: Any | None, dialect: Dialect) -> datetime | None:
        return None if value is None else value.astimezone(UTC)


GRAMS = Numeric(GRAM_DIGITS, GRAM_PLACES)


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {  # noqa: RUF012 - SQLAlchemy reads this as a plain class attribute
        datetime: UtcDateTime,
        Decimal: GRAMS,
        # none_as_null: an unknown value is SQL NULL, not the JSON word null.
        dict[str, Any]: JSONB(none_as_null=True),
        list[str]: JSONB(none_as_null=True),
    }


class IdMixin:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=new_id)


class CreatedMixin:
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class TimestampMixin(CreatedMixin):
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)


class VersionMixin:
    """Edits from two devices: the client sends back the version it read (``check_version``)."""

    version: Mapped[int] = mapped_column(default=1)

    @declared_attr.directive
    def __mapper_args__(cls) -> dict[str, Any]:
        return {"version_id_col": cls.version}

    def check_version(self, version_read: int) -> None:
        if version_read != self.version:
            raise ChangedElsewhereError(self.version)


@lru_cache
def get_engine() -> Engine:
    return create_engine(
        get_settings().database_url.get_secret_value(),
        pool_pre_ping=True,
        # Errors would otherwise quote values, such as a prompt or a token hash, in the logs.
        hide_parameters=True,
        pool_size=10,
        max_overflow=10,
        pool_timeout=POOL_TIMEOUT_S,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_S},
    )


@lru_cache
def get_lock_engine() -> Engine:
    """For a connection that is held as long as the process runs, such as the lock of a worker loop.

    Without a pool: there are more loops than connections in the pool of ``get_engine``, and those
    are for the work itself.
    """
    return create_engine(
        get_settings().database_url.get_secret_value(),
        hide_parameters=True,
        poolclass=NullPool,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_S},
    )


@lru_cache
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False)


@contextmanager
def unit_of_work(factory: sessionmaker[Session] | None = None) -> Iterator[Session]:
    """One transaction: commits at the end, rolls everything back on any error.

    When the database drops out before the commit, nothing is stored and its own error is raised.
    From the commit on that is no longer certain: ``CommitUnansweredError``.
    """
    is_committing = False

    try:
        with (factory or get_session_factory())() as session, session.begin():
            yield session

            is_committing = True
    except DBAPIError as error:
        if is_committing and is_database_outage(error):
            raise CommitUnansweredError("The commit got no answer.") from error

        raise


def _request_session() -> Iterator[Session]:
    with unit_of_work() as session:
        yield session


# Function scope: the commit happens before the response is sent, so a client that saw a success
# can rely on the change being stored.
SessionDep = Annotated[Session, Depends(_request_session, scope="function")]
