"""Tables around a file on its way in: what was turned down, the sign of life of the part that
checks files, and the drafts of the model page. Registered through ``models.py``."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin


class TurnedDownFile(IdMixin, CreatedMixin, Base):
    """A file that was refused. Nothing of it is stored but its name, the reason and the time."""

    __tablename__ = "imports_turned_down"

    drop_id: Mapped[UUID | None]
    file_name: Mapped[str]
    code: Mapped[str]  # a ``gate.RefusalCode``
    limit: Mapped[int | None] = mapped_column(BigInteger)
    measured: Mapped[int | None] = mapped_column(BigInteger)  # None: not known, never 0
    device: Mapped[str | None]
    folder_id: Mapped[UUID | None] = mapped_column(index=True)
    is_demo: Mapped[bool] = mapped_column(default=False)
    gone_at: Mapped[datetime | None]  # taken out of the list


class CheckerSign(Base):
    """When the part that checks files last said that it runs. It says nothing about the rest of
    the worker."""

    __tablename__ = "imports_checker"
    __table_args__ = (CheckConstraint("id = 1", name="one_row"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    seen_at: Mapped[datetime]


class ModelDraft(IdMixin, TimestampMixin, VersionMixin, Base):
    """Files that the owner is adding on the page of a model, until its form is saved or closed."""

    __tablename__ = "imports_model_drafts"

    model_id: Mapped[UUID] = mapped_column(index=True)
    purpose: Mapped[str]
    revision_id: Mapped[UUID | None]
    plate_id: Mapped[UUID | None]
    for_filaments: Mapped[list[Any] | None] = mapped_column(JSONB(none_as_null=True))
    draft: Mapped[dict[str, Any]]  # ``schemas_adding.ImportDraft``
    saved_at: Mapped[datetime | None]
