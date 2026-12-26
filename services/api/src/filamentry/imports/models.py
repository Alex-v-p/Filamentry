"""Tables owned by the imports module. No other module reads or writes them."""

from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from filamentry.core.database import Base, CreatedMixin, IdMixin, TimestampMixin, VersionMixin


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
    """Grams and time for one plate from one source. It needs no slice."""

    __tablename__ = "imports_estimates"

    plate_id: Mapped[UUID] = mapped_column(ForeignKey("imports_plates.id"), index=True)
    slice_id: Mapped[UUID | None] = mapped_column(ForeignKey("imports_slices.id"))
    source: Mapped[str]  # a Provenance value
    channels: Mapped[list[Any]] = mapped_column(JSONB)  # one object per material channel
    total_grams: Mapped[Decimal | None]
    duration_s: Mapped[int | None]
    grams_include_waste: Mapped[bool | None]
    conflicts: Mapped[list[str]]
    accepted_at: Mapped[datetime | None]
    superseded_by_id: Mapped[UUID | None] = mapped_column(ForeignKey("imports_estimates.id"))
    stale_reason: Mapped[str | None]


class WatchedFile(IdMixin, TimestampMixin, Base):
    """A file seen under the watched root, by its path relative to that root.

    One row per path, and beside it one for every file, of the library or with an import that still
    waits, that was written over there with bytes of another file (``is_displaced``).
    """

    __tablename__ = "imports_watched_files"
    __table_args__ = (
        Index(
            "uq_imports_watched_files_path",
            "path",
            unique=True,
            postgresql_where=text("NOT is_displaced"),
        ),
    )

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

    path: Mapped[str] = mapped_column(
        unique=True
    )  # inside the watched folder, with a "/" at the end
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
