"""Tables owned by the storage module. No other module reads or writes them."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, IdMixin

SINGLE_ROW = 1


class StorageUsage(Base):
    """How much one kind of data takes, added up every hour and after clearing."""

    __tablename__ = "storage_usage"

    kind: Mapped[str] = mapped_column(primary_key=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    measured_at: Mapped[datetime]


class WorkerPart(Base):
    """The last sign of life of one part of the worker, copied from its own files."""

    __tablename__ = "storage_worker_parts"

    name: Mapped[str] = mapped_column(primary_key=True)
    last_sign_at: Mapped[datetime]
    max_silence_s: Mapped[float]
    # When the worker wrote this row. An old time means that the whole worker is gone.
    reported_at: Mapped[datetime]


class StorageWatch(Base):
    """Since when something is out of reach, as the worker noticed. One row."""

    __tablename__ = "storage_watch"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    files_lost_at: Mapped[datetime | None]
    ai_lost_at: Mapped[datetime | None]


class DataMark(Base):
    """What tells this set of data from every other one. One row, which the migration makes."""

    __tablename__ = "storage_data_mark"
    __table_args__ = (CheckConstraint(f"id = {SINGLE_ROW}", name="single_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    mark: Mapped[UUID]


class Restore(IdMixin, Base):
    """A restore that ended. A good one is stored in the data that it brought back.

    So these rows are about the history that this database has, and tell which backups hold another
    one: those made after ``backup_at`` and before ``ended_at``.
    """

    __tablename__ = "storage_restores"

    backup_name: Mapped[str]
    # Unknown when the backup was too damaged to tell.
    backup_at: Mapped[datetime | None]
    ended_at: Mapped[datetime]
    outcome: Mapped[str]
    problem: Mapped[str | None]
