"""Tables owned by the library module. No other module reads or writes them."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin


class StoredFile(IdMixin, CreatedMixin, Base):
    """Immutable bytes, addressed by content hash. Names live on the references to it."""

    __tablename__ = "library_stored_files"

    sha256: Mapped[str] = mapped_column(unique=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)


class Model(IdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "library_models"

    name: Mapped[str]
    description: Mapped[str | None] = mapped_column(Text)
    creator: Mapped[str | None]
    origin: Mapped[str | None]
    source_url: Mapped[str | None] = mapped_column(Text)
    licence: Mapped[str | None]
    notes: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None]


class Part(IdMixin, TimestampMixin, VersionMixin, Base):
    """A model has at least one part. ``name`` is null for the only part of a simple model."""

    __tablename__ = "library_parts"
    __table_args__ = (
        UniqueConstraint("model_id", "name", postgresql_nulls_not_distinct=True),
        CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"))
    name: Mapped[str | None]
    quantity: Mapped[int]
    optional: Mapped[bool]
    position: Mapped[int]
    archived_at: Mapped[datetime | None]


class Revision(IdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "library_revisions"
    __table_args__ = (UniqueConstraint("part_id", "label"),)

    part_id: Mapped[UUID] = mapped_column(ForeignKey("library_parts.id"))
    label: Mapped[str]
    notes: Mapped[str | None] = mapped_column(Text)
    fit: Mapped[str]


class ModelFile(IdMixin, CreatedMixin, Base):
    """A named reference to stored bytes, from one revision or from the model as a whole."""

    __tablename__ = "library_model_files"

    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"), index=True)
    revision_id: Mapped[UUID | None] = mapped_column(ForeignKey("library_revisions.id"), index=True)
    stored_file_id: Mapped[UUID] = mapped_column(ForeignKey("library_stored_files.id"), index=True)
    display_name: Mapped[str]
    role: Mapped[str]
    watched_path: Mapped[str | None] = mapped_column(Text)
    missing_since: Mapped[datetime | None]


class Derivative(IdMixin, TimestampMixin, Base):
    """A rebuildable file made from an original, such as a thumbnail."""

    __tablename__ = "library_derivatives"
    __table_args__ = (UniqueConstraint("stored_file_id", "kind"),)

    stored_file_id: Mapped[UUID] = mapped_column(ForeignKey("library_stored_files.id"))
    kind: Mapped[str]
    path: Mapped[str]
    media_type: Mapped[str]
    details: Mapped[dict[str, Any]]
