"""Tables owned by the library module. No other module reads or writes them."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Numeric,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin

# Sizes are in the file's own unit, which can be as large as a metre.
SIZE = Numeric(14, 4)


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
    licence: Mapped[str | None]
    attribution: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    archived_at: Mapped[datetime | None]
    favourited_at: Mapped[datetime | None]
    last_opened_at: Mapped[datetime | None]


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
    kind: Mapped[str]
    position: Mapped[int]
    archived_at: Mapped[datetime | None]
    merged_into_id: Mapped[UUID | None] = mapped_column(ForeignKey("library_parts.id"))


class Revision(IdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "library_revisions"
    __table_args__ = (
        UniqueConstraint("part_id", "label"),
        Index(
            "uq_library_revisions_preferred",
            "part_id",
            unique=True,
            postgresql_where=text("preferred_at IS NOT NULL"),
        ),
    )

    part_id: Mapped[UUID] = mapped_column(ForeignKey("library_parts.id"))
    label: Mapped[str]
    notes: Mapped[str | None] = mapped_column(Text)
    fit: Mapped[str]  # the verdict of the latest fit record, kept here for filtering
    preferred_at: Mapped[datetime | None]
    archived_at: Mapped[datetime | None]


class FitRecord(IdMixin, CreatedMixin, Base):
    """One verdict of the owner on a revision. Records are added, never rewritten."""

    __tablename__ = "library_fit_records"

    revision_id: Mapped[UUID] = mapped_column(ForeignKey("library_revisions.id"), index=True)
    verdict: Mapped[str]
    note: Mapped[str | None] = mapped_column(Text)
    noted_on: Mapped[date]
    attempt_id: Mapped[UUID | None]


class PrintRecord(IdMixin, TimestampMixin, Base):
    """What the printer module (or an import) reported about one finished print of a revision.

    Without a revision: something of this model was printed, but nobody knows which parts.
    """

    __tablename__ = "library_prints"
    __table_args__ = (
        UniqueConstraint("attempt_id", "revision_id"),
        Index(
            "uq_library_prints_unknown_contents",
            "attempt_id",
            "model_id",
            unique=True,
            postgresql_where=text("revision_id IS NULL"),
        ),
    )

    attempt_id: Mapped[UUID | None]
    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"), index=True)
    revision_id: Mapped[UUID | None] = mapped_column(ForeignKey("library_revisions.id"), index=True)
    outcome: Mapped[str]
    copies: Mapped[int | None]
    copies_good: Mapped[int | None]
    copies_failed: Mapped[int | None]
    finished_at: Mapped[datetime | None]
    printer_name: Mapped[str | None]
    material: Mapped[str | None]
    colour_name: Mapped[str | None]
    grams: Mapped[Decimal | None]
    grams_provenance: Mapped[str | None]
    plate_grams: Mapped[Decimal | None]
    duration_s: Mapped[int | None]
    notes: Mapped[str | None] = mapped_column(Text)
    simulated: Mapped[bool]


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


class FileHold(CreatedMixin, Base):
    """Stored bytes used by a record of another module, such as the photo of a print.

    Whoever removes unused originals must leave these alone; the foreign key refuses it too.
    """

    __tablename__ = "library_file_holds"

    # One file per holder: the module's own word for the record, such as "attempt_photo".
    holder_type: Mapped[str] = mapped_column(primary_key=True)
    holder_id: Mapped[UUID] = mapped_column(primary_key=True)
    stored_file_id: Mapped[UUID] = mapped_column(ForeignKey("library_stored_files.id"), index=True)


class Derivative(IdMixin, TimestampMixin, Base):
    """A rebuildable file made from an original, such as a thumbnail."""

    __tablename__ = "library_derivatives"
    __table_args__ = (UniqueConstraint("stored_file_id", "kind"),)

    stored_file_id: Mapped[UUID] = mapped_column(ForeignKey("library_stored_files.id"))
    kind: Mapped[str]
    path: Mapped[str]
    media_type: Mapped[str]
    details: Mapped[dict[str, Any]]


class FileFacts(Base):
    """What parsing the stored bytes found. Null sizes mean unknown."""

    __tablename__ = "library_file_facts"

    stored_file_id: Mapped[UUID] = mapped_column(
        ForeignKey("library_stored_files.id"), primary_key=True
    )
    size_x: Mapped[Decimal | None] = mapped_column(SIZE)
    size_y: Mapped[Decimal | None] = mapped_column(SIZE)
    size_z: Mapped[Decimal | None] = mapped_column(SIZE)
    unit: Mapped[str | None]
    unit_provenance: Mapped[str | None]
    triangle_count: Mapped[int | None]
    component_count: Mapped[int | None]
    problem: Mapped[str | None] = mapped_column(Text)


class Tag(IdMixin, TimestampMixin, Base):
    """The state of one tag on one model. A rejected row is the memory of the rejection."""

    __tablename__ = "library_tags"
    __table_args__ = (UniqueConstraint("model_id", "key"),)

    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"))
    key: Mapped[str]  # normalised label
    label: Mapped[str]
    state: Mapped[str]
    # Set when a proposal is behind the tag: which one, from where and who let it in.
    proposal_id: Mapped[UUID | None]
    origin: Mapped[str | None]
    applied_by: Mapped[str | None]
    # When the owner last added, removed, locked or decided it; older suggestions are stale.
    owner_changed_at: Mapped[datetime | None]


class TagProposal(CreatedMixin, Base):
    """Every proposal that was made, so that deciding it works after later reruns."""

    __tablename__ = "library_tag_proposals"

    proposal_id: Mapped[UUID] = mapped_column(primary_key=True)
    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"))
    key: Mapped[str]
    origin: Mapped[str]
    evidence: Mapped[dict[str, Any]]
    # The last decision on it; null while it is open.
    accepted: Mapped[bool | None]
    decided_at: Mapped[datetime | None]


class Alias(Base):
    __tablename__ = "library_aliases"

    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"), primary_key=True)
    key: Mapped[str] = mapped_column(primary_key=True)
    label: Mapped[str]


class Collection(IdMixin, CreatedMixin, Base):
    __tablename__ = "library_collections"

    name: Mapped[str]
    key: Mapped[str] = mapped_column(unique=True)


class CollectionMember(Base):
    __tablename__ = "library_collection_models"

    collection_id: Mapped[UUID] = mapped_column(
        ForeignKey("library_collections.id"), primary_key=True
    )
    model_id: Mapped[UUID] = mapped_column(
        ForeignKey("library_models.id"), primary_key=True, index=True
    )


class SourceLink(IdMixin, CreatedMixin, Base):
    """A saved web address. It is stored and shown, never fetched."""

    __tablename__ = "library_source_links"
    __table_args__ = (UniqueConstraint("model_id", "url_key"),)

    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"))
    url: Mapped[str] = mapped_column(Text)
    url_key: Mapped[str] = mapped_column(Text, index=True)
    label: Mapped[str | None]


class SearchWord(IdMixin, Base):
    """The lexical index: one row per word of each searchable text of a model."""

    __tablename__ = "library_search_words"

    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"), index=True)
    field: Mapped[str]
    value: Mapped[str] = mapped_column(Text)  # the original text, shown as evidence
    word: Mapped[str]  # folded
