"""Tables owned by the imports module. No other module reads or writes them."""

from datetime import datetime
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

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin

# Tables that live in files of their own. This module is the one that gets registered.
from filamentry.imports.drops import models as _drop_tables  # noqa: F401
from filamentry.imports.folders import models as _folder_tables  # noqa: F401
from filamentry.imports.models_adding import CheckerSign, ModelDraft, TurnedDownFile

__all__ = [
    "CheckerSign",
    "Estimate",
    "ImportRecord",
    "ModelDraft",
    "Plate",
    "PlateContentRow",
    "PlateEvent",
    "PlateStateRow",
    "ProjectObject",
    "RevisionShapeRow",
    "Shape",
    "Slice",
    "SlicerProject",
    "TurnedDownFile",
    "WatchedFile",
    "WatchedFolder",
    "WatchedSubfolder",
]


class ImportRecord(IdMixin, TimestampMixin, VersionMixin, Base):
    """One handed-in file and what became of it."""

    __tablename__ = "imports_records"

    batch_id: Mapped[UUID] = mapped_column(index=True)  # files handed in together
    source: Mapped[str]  # "upload" or "watched"
    file_name: Mapped[str]
    stored_file_id: Mapped[UUID] = mapped_column(index=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    role: Mapped[str]
    status: Mapped[str] = mapped_column(index=True)

    target_kind: Mapped[str]
    target_model_id: Mapped[UUID | None]
    target_revision_id: Mapped[UUID | None]
    new_model_name: Mapped[str | None]
    # The owner already confirmed that these files belong together, so nothing is asked.
    grouped: Mapped[bool] = mapped_column(default=False)
    # Its model was made from this file, so the entry about the model says that it was added.
    starts_model: Mapped[bool] = mapped_column(default=False)
    # The owner chose to keep known bytes as their own reference.
    keep_separate: Mapped[bool] = mapped_column(default=False)
    duplicate_of_id: Mapped[UUID | None] = mapped_column(ForeignKey("imports_records.id"))

    model_id: Mapped[UUID | None] = mapped_column(index=True)
    revision_id: Mapped[UUID | None]
    model_file_id: Mapped[UUID | None]
    project_id: Mapped[UUID | None] = mapped_column(ForeignKey("imports_projects.id"))

    job_id: Mapped[UUID | None]
    reason_code: Mapped[str | None]
    reason: Mapped[str | None] = mapped_column(Text)
    found: Mapped[dict[str, Any] | None]  # the reader's result, kept for later decisions
    question: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    watched_path: Mapped[str | None] = mapped_column(Text)
    # Set instead of the path while its file is written over: the ``WatchedFile`` that remembers it.
    displaced_file_id: Mapped[UUID | None]
    # Parts of the model that this file has no object for. Nothing is removed because of it.
    parts_not_in_file: Mapped[list[str] | None]
    finished_at: Mapped[datetime | None]

    # Nothing of the file joins the library before the owner adds it. False: he already did, such as
    # for a group of a watched folder, so it is filed as soon as it is read.
    waits_for_owner: Mapped[bool] = mapped_column(default=False)
    automatic: Mapped[bool] = mapped_column(default=False)
    # Files dropped together. The page sends one request per file, so ``batch_id`` can't tell.
    drop_id: Mapped[UUID | None] = mapped_column(index=True)
    # The import that this file goes with. Together they are one import, with one address.
    goes_with_id: Mapped[UUID | None] = mapped_column(ForeignKey("imports_records.id"), index=True)
    # "Keep them apart": never paired by itself again.
    kept_apart: Mapped[bool] = mapped_column(default=False)
    # What the owner typed and chose so far: ``schemas_adding.ImportDraft``.
    draft: Mapped[dict[str, Any] | None]
    # Of a file on the page of a model: it stands in no list.
    model_draft_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("imports_model_drafts.id"), index=True
    )
    device: Mapped[str | None]  # "computer" or "phone"
    folder_id: Mapped[UUID | None] = mapped_column(ForeignKey("imports_folders.id"), index=True)
    is_demo: Mapped[bool] = mapped_column(default=False)
    # The limit that stopped the reading. ``problem_measured`` None: more than the limit.
    problem_limit: Mapped[int | None] = mapped_column(BigInteger)
    problem_measured: Mapped[int | None] = mapped_column(BigInteger)
    # Shapes that aren't equal by fingerprint, compared exactly: see ``shape_matches.py``.
    shape_matches: Mapped[list[Any] | None] = mapped_column(JSONB(none_as_null=True))
    # The first file after "Replace the file", until its undo has passed.
    replaced_file: Mapped[dict[str, Any] | None]
    added_at: Mapped[datetime | None]
    # What the model looked like after adding or automatic enrichment, for Undo.
    added_state: Mapped[str | None]
    # The files of the import, also those that stayed behind; when it joined a model that was there
    # also the rows that it changed, as they were. Kept until its undo has passed: ``adding.py``.
    added_before: Mapped[dict[str, Any] | None]
    gone_at: Mapped[datetime | None]  # discarded or cancelled


class SlicerProject(IdMixin, TimestampMixin, Base):
    """A project (or a lone slice) as one file reference of a model brought it in."""

    __tablename__ = "imports_projects"

    model_id: Mapped[UUID] = mapped_column(index=True)
    revision_id: Mapped[UUID | None]
    model_file_id: Mapped[UUID] = mapped_column(unique=True)
    stored_file_id: Mapped[UUID]
    display_name: Mapped[str]
    fingerprint: Mapped[str | None] = mapped_column(index=True)  # shape of the newest meshes
    printer_model: Mapped[str | None]
    nozzle_mm: Mapped[Decimal | None]
    bed_type: Mapped[str | None]
    layer_height_mm: Mapped[Decimal | None]
    authoring_tool: Mapped[str | None]


class Plate(IdMixin, TimestampMixin, VersionMixin, Base):
    __tablename__ = "imports_plates"
    __table_args__ = (UniqueConstraint("project_id", "slicer_plate_id"),)

    project_id: Mapped[UUID | None] = mapped_column(ForeignKey("imports_projects.id"))
    model_id: Mapped[UUID] = mapped_column(index=True)
    slicer_plate_id: Mapped[str]  # as written by the slicer, leading zeros included
    position: Mapped[int]  # display order, never identity
    name: Mapped[str]
    source_key: Mapped[str | None] = mapped_column(unique=True)
    objects: Mapped[dict[str, Any]]  # object key -> copies on this plate, as the file says
    unassigned_objects: Mapped[list[str]]  # one name per placed object without a part
    archived_at: Mapped[datetime | None]


class PlateContentRow(Base):
    __tablename__ = "imports_plate_contents"
    __table_args__ = (CheckConstraint("copies > 0", name="copies_positive"),)

    plate_id: Mapped[UUID] = mapped_column(ForeignKey("imports_plates.id"), primary_key=True)
    revision_id: Mapped[UUID] = mapped_column(primary_key=True, index=True)
    copies: Mapped[int]
    channels: Mapped[list[Any] | None] = mapped_column(JSONB(none_as_null=True))


class ProjectObject(IdMixin, TimestampMixin, Base):
    """One object of a project's file and the part revision it is a copy of."""

    __tablename__ = "imports_objects"
    __table_args__ = (UniqueConstraint("project_id", "key"),)

    project_id: Mapped[UUID] = mapped_column(ForeignKey("imports_projects.id"))
    key: Mapped[str]  # stable across re-exports, see ParsedObject.key
    name: Mapped[str]
    fingerprint: Mapped[str | None]  # shape of this object alone
    revision_id: Mapped[UUID | None]  # None: not linked to a part yet


class Slice(IdMixin, CreatedMixin, Base):
    """What one file says about one plate. Never edited; only ``is_current`` moves."""

    __tablename__ = "imports_slices"
    __table_args__ = (
        UniqueConstraint("plate_id", "model_file_id"),
        Index(
            "uq_imports_slices_current",
            "plate_id",
            unique=True,
            postgresql_where=text("is_current"),
        ),
    )

    plate_id: Mapped[UUID] = mapped_column(ForeignKey("imports_plates.id"))
    model_file_id: Mapped[UUID]
    stored_file_id: Mapped[UUID]
    is_current: Mapped[bool]
    has_printable_payload: Mapped[bool]
    payload_sha256: Mapped[str | None] = mapped_column(index=True)
    printer_model: Mapped[str | None]
    nozzle_mm: Mapped[Decimal | None]
    bed_type: Mapped[str | None]
    layer_height_mm: Mapped[Decimal | None]
    authoring_tool: Mapped[str | None]
    estimate_tool: Mapped[str | None]
    # What the plate printed with this slice. None: no part was linked to it then.
    contents: Mapped[list[Any] | None] = mapped_column(JSONB(none_as_null=True))


class Estimate(IdMixin, CreatedMixin, Base):
    """A set of figures: the grams and time of one plate from one source. It needs no slice.

    Whether they count is worked out at every read (``estimate_state.py``). Only their place is
    stored, and that follows from the events of the plate (``figure_store.py``).
    """

    __tablename__ = "imports_figures"
    __table_args__ = (
        Index(
            "uq_imports_figures_in_use",
            "plate_id",
            unique=True,
            postgresql_where=text("is_in_use"),
        ),
    )

    plate_id: Mapped[UUID] = mapped_column(ForeignKey("imports_plates.id"), index=True)
    slice_id: Mapped[UUID | None] = mapped_column(ForeignKey("imports_slices.id"))
    model_file_id: Mapped[UUID | None] = mapped_column(index=True)
    source: Mapped[str]  # a Provenance value
    origin: Mapped[str]  # what kind of file or act: see ``figures/facts.py``
    channels: Mapped[list[Any]] = mapped_column(JSONB)  # one object per material channel
    total_grams: Mapped[Decimal | None]
    duration_s: Mapped[int | None]
    grams_include_waste: Mapped[bool | None]
    # Two values for one thing, both kept, until the owner chooses or enters the split.
    conflicts: Mapped[list[Any]] = mapped_column(JSONB)
    # "probably_missing": colour changes take more than these grams.
    colour_change_waste: Mapped[str | None]
    # Another filament that the owner chose these for: a list of material and colour.
    for_filaments: Mapped[list[Any] | None] = mapped_column(JSONB(none_as_null=True))
    # "in_use", "beside" or "history"; None once another set took over or the file moved away.
    place: Mapped[str | None]
    # In use for the filament that the plate has now. At most one per plate.
    is_in_use: Mapped[bool] = mapped_column(default=False)


class PlateEvent(IdMixin, Base):
    """Something that happened to a plate (E1 to E23 of D3). Never edited or deleted.

    The state of a plate is what its events add up to, so taking one back is leaving it out.
    """

    __tablename__ = "imports_plate_events"
    __table_args__ = (UniqueConstraint("plate_id", "number"),)

    plate_id: Mapped[UUID] = mapped_column(ForeignKey("imports_plates.id"))
    number: Mapped[int]  # their order on the plate
    kind: Mapped[str]  # the name of the class in ``figures/events.py``
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    actor: Mapped[str]
    task: Mapped[UUID] = mapped_column(index=True)  # one answer can be about several plates
    at: Mapped[datetime]
    undone_at: Mapped[datetime | None]


class PlateStateRow(Base):
    """What the events of a plate add up to: its project per combination of revisions, the open
    questions, the changes made here and the place of every set of figures."""

    __tablename__ = "imports_plate_states"

    plate_id: Mapped[UUID] = mapped_column(ForeignKey("imports_plates.id"), primary_key=True)
    state: Mapped[dict[str, Any]] = mapped_column(JSONB)
    last_number: Mapped[int]
    has_open_question: Mapped[bool] = mapped_column(index=True)


class Shape(Base):
    """A shape by its fingerprint. ``same_as`` names the one that it turned out to be equal to."""

    __tablename__ = "imports_shapes"

    fingerprint: Mapped[str] = mapped_column(primary_key=True)
    same_as: Mapped[str | None] = mapped_column(ForeignKey("imports_shapes.fingerprint"))
    # To find shapes worth comparing exactly, and a file that holds this one. Sizes are in mm, the
    # shortest side first. None: not noted.
    triangle_count: Mapped[int | None] = mapped_column(index=True)
    shortest_mm: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    middle_mm: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    longest_mm: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), index=True)
    stored_file_id: Mapped[UUID | None]
    file_name: Mapped[str | None]
    object_key: Mapped[str | None]


class RevisionShapeRow(IdMixin, Base):
    """A file that holds the shape of a revision. The newest other shape is the one that counts."""

    __tablename__ = "imports_revision_shapes"
    __table_args__ = (
        # Named here, because the usual name is longer than PostgreSQL allows.
        UniqueConstraint(
            "revision_id",
            "model_file_id",
            "is_accepted_beside",
            name="uq_imports_revision_shapes_file",
        ),
    )

    revision_id: Mapped[UUID] = mapped_column(index=True)
    model_file_id: Mapped[UUID] = mapped_column(index=True)
    shapes: Mapped[list[Any]] = mapped_column(JSONB)
    batch_id: Mapped[UUID | None]  # files that came together
    added_at: Mapped[datetime]
    has_save_date: Mapped[bool]
    # "Sliced again": accepted beside the shape that the revision has.
    is_accepted_beside: Mapped[bool] = mapped_column(default=False)
    gone_at: Mapped[datetime | None]


class WatchedFile(IdMixin, TimestampMixin, Base):
    """A file seen under the watched root, by its path relative to that root.

    One row per path, and beside it one for every file, of the library or with an import that still
    waits, that was written over there with bytes of another file (``is_displaced``).
    """

    __tablename__ = "imports_watched_files"
    __table_args__ = (
        Index(
            "uq_imports_watched_files_path",
            "folder_id",
            "path",
            unique=True,
            postgresql_where=text("NOT is_displaced"),
            postgresql_nulls_not_distinct=True,
        ),
    )

    # None: the one folder of before there were several.
    folder_id: Mapped[UUID | None] = mapped_column(ForeignKey("imports_folders.id"))

    path: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    mtime_ns: Mapped[int] = mapped_column(BigInteger)
    unchanged_since: Mapped[datetime]  # when this size and time were first seen
    state: Mapped[str]
    sha256: Mapped[str | None] = mapped_column(index=True)
    # The app's copy of the content that was last read here. None for a file that was only compared.
    stored_file_id: Mapped[UUID | None]
    model_id: Mapped[UUID | None]
    model_file_id: Mapped[UUID | None]
    # The group it was accepted in, until its entry in the history is written; see
    # ``watched_acceptance.py``.
    group_key: Mapped[str | None]
    group_name: Mapped[str | None]
    # The model that was made when this file was copied, until that entry is written.
    added_model_id: Mapped[UUID | None]
    # The content as it was read to compare it with a moved file, while size and time stay.
    seen_sha256: Mapped[str | None]
    # A new file that no entry in the history has told of yet.
    is_untold: Mapped[bool] = mapped_column(default=False)
    # Not in the last list of the folder, although its part of the folder could be looked at.
    is_gone: Mapped[bool] = mapped_column(default=False)
    # A file whose place holds the bytes of another one now. ``path`` is where it was, and
    # it stays gone until its own bytes are found, see ``watched_known.py``.
    is_displaced: Mapped[bool] = mapped_column(default=False)
    # A copy that was written over such a file, so it may be that of one of two swapped names.
    replaced_library_file: Mapped[bool] = mapped_column(default=False)
    # Checks that were completed without it.
    absent_scans: Mapped[int] = mapped_column(default=0)
    missing_since: Mapped[datetime | None]
    note: Mapped[str | None]


class WatchedFolder(Base):
    """The one watched root: whether it can be trusted and when it was last read."""

    __tablename__ = "imports_watched_folder"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    root_identity: Mapped[str | None]  # of the last good check, or the one the owner confirmed
    # The other disk that waits for the owner's answer, see ``watched_disk.py``.
    other_identity: Mapped[str | None]
    # Which question that is: a new one for every other disk, so an old page answers nothing.
    disk_question_id: Mapped[UUID | None]
    state: Mapped[str]
    state_since: Mapped[datetime | None]
    # The history says that it is out of reach, and not yet that it is back.
    loss_recorded: Mapped[bool] = mapped_column(default=False)
    last_scan_at: Mapped[datetime | None]
    last_successful_scan_at: Mapped[datetime | None]
    preview_accepted_at: Mapped[datetime | None]
    # Since when it is out of reach or on another disk, whichever of the two it is now.
    lost_since: Mapped[datetime | None]
    lost_reason: Mapped[str | None]  # which of the two, and since when it is that one
    reason_since: Mapped[datetime | None]
    # What the alert about that says, see ``watched_alerts.py``. None: there is no alert.
    alerted_reason: Mapped[str | None]
    skipped: Mapped[list[str]]  # links and unreadable entries of the last scan


class WatchedSubfolder(IdMixin, Base):
    """A folder inside the watched one that is, or was, on a disk of its own, such as a share.

    See ``watched_subfolders.py``.
    """

    __tablename__ = "imports_watched_subfolders"
    __table_args__ = (UniqueConstraint("folder_id", "path", postgresql_nulls_not_distinct=True),)

    folder_id: Mapped[UUID | None] = mapped_column(ForeignKey("imports_folders.id"))
    path: Mapped[str]  # inside the watched folder, with a "/" at the end
    # The disk of the last good check, or the one the owner confirmed. None: the disk of the folder
    # around it, so it is an ordinary folder.
    disk: Mapped[str | None]
    # What is there now and waits for the owner's answer; None is an ordinary folder here too.
    other_disk: Mapped[str | None]
    # Which question that is: a new one for every change, so an old page answers nothing.
    question_id: Mapped[UUID | None]
    state: Mapped[str]
    lost_since: Mapped[datetime | None]
    lost_reason: Mapped[str | None]  # which of the two, and since when it is that one
    reason_since: Mapped[datetime | None]
    alerted_reason: Mapped[str | None]
    # The owner said "It really is empty" or "Yes, it's gone".
    is_empty_confirmed: Mapped[bool] = mapped_column(default=False)
    is_gone_confirmed: Mapped[bool] = mapped_column(default=False)
