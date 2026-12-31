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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.clock import utc_now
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
    # Came with the sample data. Only loading it sets this.
    is_demo: Mapped[bool]
    # The size that the owner typed while there is no revision, in millimetres. The first revision
    # takes it over. A side that nobody measured is null.
    entered_size_x: Mapped[Decimal | None] = mapped_column(SIZE)
    entered_size_y: Mapped[Decimal | None] = mapped_column(SIZE)
    entered_size_z: Mapped[Decimal | None] = mapped_column(SIZE)
    entered_size_at: Mapped[datetime | None]
    # "Keep my own tags": nothing is suggested or added by itself any more.
    own_tags_only: Mapped[bool] = mapped_column(default=False)
    # Set while the description is a suggestion that the owner accepted; an edit clears both.
    description_proposal_id: Mapped[UUID | None]
    description_accepted_at: Mapped[datetime | None]


class ModelFilament(Base):
    """What the slicer files of a model say it is printed in, one row per channel."""

    __tablename__ = "library_model_filaments"

    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    material: Mapped[str | None]
    colour_name: Mapped[str | None]
    colour_hex: Mapped[str | None]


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
    # The owner's default filaments: [{material, colour_name, colour_hex}]. Null: not set, so what
    # the slicer files say counts.
    filaments: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB(none_as_null=True))
    # The parts of a model with this set have to be printed in one and the same colour.
    shares_colour: Mapped[bool] = mapped_column(default=False)


class Revision(IdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "library_revisions"
    __table_args__ = (
        # Capitals don't make another name, and a deleted revision gives its name free.
        Index(
            "uq_library_revisions_label",
            "part_id",
            text("lower(label)"),
            unique=True,
            postgresql_where=text("archived_at IS NULL"),
        ),
        Index(
            "uq_library_revisions_preferred",
            "part_id",
            unique=True,
            postgresql_where=text("preferred_at IS NOT NULL"),
        ),
    )

    part_id: Mapped[UUID] = mapped_column(ForeignKey("library_parts.id"), index=True)
    label: Mapped[str]
    notes: Mapped[str | None] = mapped_column(Text)
    fit: Mapped[str]  # the verdict of the latest fit record, kept here for filtering
    # Stored as the choice for this part; at most one revision has it.
    preferred_at: Mapped[datetime | None]
    # The app stored that choice, so that nothing else came into use by itself
    # (``in_use.keep_in_use``).
    kept_by_app: Mapped[bool] = mapped_column(default=False)
    archived_at: Mapped[datetime | None]
    # The revision with the same shape that this one became part of, when two parts were merged.
    merged_into_id: Mapped[UUID | None] = mapped_column(ForeignKey("library_revisions.id"))
    # What the owner says the numbers in its files mean, for files without a unit. Null: not said.
    unit_choice: Mapped[str | None]
    unit_set_at: Mapped[datetime | None]
    # Measured by the owner, in millimetres. A side that nobody measured is null.
    entered_size_x: Mapped[Decimal | None] = mapped_column(SIZE)
    entered_size_y: Mapped[Decimal | None] = mapped_column(SIZE)
    entered_size_z: Mapped[Decimal | None] = mapped_column(SIZE)
    entered_size_at: Mapped[datetime | None]


class FitRecord(IdMixin, CreatedMixin, Base):
    """One verdict of the owner on a revision. A verdict itself is never rewritten.

    The fit of the revision is the latest one by date, among those that no later answer replaced.
    """

    __tablename__ = "library_fit_records"

    revision_id: Mapped[UUID] = mapped_column(ForeignKey("library_revisions.id"), index=True)
    verdict: Mapped[str]
    note: Mapped[str | None] = mapped_column(Text)
    noted_on: Mapped[date]
    # The print it was tried on. Dropped when that print turns out to be about something else.
    attempt_id: Mapped[UUID | None]
    # What was wrong: codes of ``FitReason``, and the owner's words for "something else".
    reasons: Mapped[list[str]] = mapped_column(JSONB, default=list)
    other_reason: Mapped[str | None] = mapped_column(Text)
    # The owner gave another answer, or the print turned out not to be of this model.
    replaced_at: Mapped[datetime | None]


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
    __table_args__ = (
        Index(
            "uq_library_model_files_cover",
            "model_id",
            unique=True,
            postgresql_where=text("is_cover"),
        ),
    )

    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"), index=True)
    revision_id: Mapped[UUID | None] = mapped_column(ForeignKey("library_revisions.id"), index=True)
    stored_file_id: Mapped[UUID] = mapped_column(ForeignKey("library_stored_files.id"), index=True)
    display_name: Mapped[str]
    role: Mapped[str]
    watched_path: Mapped[str | None] = mapped_column(Text)
    missing_since: Mapped[datetime | None]
    # The picture that the owner chose to stand for the model; at most one.
    is_cover: Mapped[bool] = mapped_column(default=False)


class RemovedFile(Base):
    """A reference that was taken out of its model and can still be put back.

    The bytes are held for as long as this row exists (``file_changes.py``).
    """

    __tablename__ = "library_removed_files"

    # The ID that the reference had and gets back.
    model_file_id: Mapped[UUID] = mapped_column(primary_key=True)
    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"), index=True)
    reference: Mapped[dict[str, Any]]  # its columns
    removed_at: Mapped[datetime]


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
    is_closed: Mapped[bool | None]  # False: the mesh has holes; null: not checked
    # Only of a file with several plates: per plate [x, y, z] as text, in the file's own unit.
    plate_sizes: Mapped[list[list[str]] | None] = mapped_column(JSONB(none_as_null=True))
    problem: Mapped[str | None] = mapped_column(Text)


class TagName(IdMixin, TimestampMixin, VersionMixin, Base):
    """A tag the owner has, also when no model has it any more. It says how the tag is written."""

    __tablename__ = "library_tag_names"

    key: Mapped[str] = mapped_column(unique=True)
    label: Mapped[str]


class Tag(IdMixin, TimestampMixin, Base):
    """The state of one tag on one model. A rejected row is the memory of the rejection.

    ``key`` is that of its ``TagName``. A tag that was only suggested has none yet.
    """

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


class Alias(IdMixin, VersionMixin, Base):
    """Another name of a model. The owner sees "other name", never "alias"."""

    __tablename__ = "library_aliases"
    __table_args__ = (UniqueConstraint("model_id", "key"),)

    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"))
    key: Mapped[str]
    label: Mapped[str]


class Collection(IdMixin, CreatedMixin, VersionMixin, Base):
    __tablename__ = "library_collections"

    name: Mapped[str]
    key: Mapped[str] = mapped_column(unique=True)
    # Opened, or a model added.
    last_used_at: Mapped[datetime] = mapped_column(default=utc_now)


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
    # What the source page calls the version of its file.
    version_text: Mapped[str | None]
    # Marked by the owner: the app never opens the address.
    not_working_since: Mapped[datetime | None]


class RelatedModels(Base):
    """The owner's answer to "Looks like another model", once per pair."""

    __tablename__ = "library_related_models"
    __table_args__ = (CheckConstraint("first_id < second_id", name="in_order"),)

    # The smaller ID of the two, so that a pair is one row.
    first_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"), primary_key=True)
    second_id: Mapped[UUID] = mapped_column(
        ForeignKey("library_models.id"), primary_key=True, index=True
    )
    answer: Mapped[str]
    answered_at: Mapped[datetime]


class SearchWord(IdMixin, Base):
    """The lexical index: one row per word of each searchable text of a model."""

    __tablename__ = "library_search_words"

    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"), index=True)
    field: Mapped[str]
    value: Mapped[str] = mapped_column(Text)  # the original text, shown as evidence
    word: Mapped[str]  # folded
    # Only for the name of a part.
    part_id: Mapped[UUID | None] = mapped_column(ForeignKey("library_parts.id"))


class SavedSearch(IdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "library_saved_searches"

    name: Mapped[str]
    key: Mapped[str] = mapped_column(unique=True)
    filters: Mapped[dict[str, Any]]  # ``SavedFilters``
    # How the tags and collections in it are called, by ID, for when one is deleted.
    names: Mapped[dict[str, Any]]


class RecentSearch(IdMixin, Base):
    """What the owner searched for, once per wording. The oldest ones are dropped."""

    __tablename__ = "library_recent_searches"

    key: Mapped[str] = mapped_column(unique=True)
    text: Mapped[str]
    searched_at: Mapped[datetime]
    # The last model that was opened from its results.
    opened_model_id: Mapped[UUID | None] = mapped_column(ForeignKey("library_models.id"))
    opened_at: Mapped[datetime | None]


class DeclinedName(CreatedMixin, Base):
    """Words that the owner doesn't want as another name of this model."""

    __tablename__ = "library_declined_names"

    model_id: Mapped[UUID] = mapped_column(ForeignKey("library_models.id"), primary_key=True)
    key: Mapped[str] = mapped_column(primary_key=True)


class UndoRow(IdMixin, Base):
    """What one entry of the history changed in one row, so that an undo can put it back.

    ``before`` null: the entry added the row. ``after`` null: it removed the row. Otherwise both
    hold only the columns that changed. See ``undo_rows.py``.
    """

    __tablename__ = "library_undo_rows"

    event_id: Mapped[UUID] = mapped_column(index=True)
    # Deleting the model for good deletes what is kept here about it.
    model_id: Mapped[UUID | None] = mapped_column(ForeignKey("library_models.id"), index=True)
    position: Mapped[int]
    table: Mapped[str]
    key: Mapped[list[str]]
    before: Mapped[dict[str, Any] | None]
    after: Mapped[dict[str, Any] | None]
