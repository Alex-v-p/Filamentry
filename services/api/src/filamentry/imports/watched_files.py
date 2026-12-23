"""Taking one stable watched file into the library and queueing its reading."""

import os
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path, PurePosixPath
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, OWNER, ActivityOutcome, LinkedItem
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import DomainError
from filamentry.core.ids import new_id
from filamentry.core.settings import get_settings
from filamentry.imports import history, history_text, pipeline
from filamentry.imports.contracts import ImportStatus, ImportTargetKind
from filamentry.imports.folder_reading import open_inside
from filamentry.imports.models import ImportRecord, WatchedFile, WatchedFolder
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, NewModel


class FileState(StrEnum):
    OBSERVED = "observed"  # waiting to stay unchanged
    PROPOSED = "proposed"  # in the first preview
    PROPOSED_CHANGED = "proposed_changed"  # saved again since; waiting to stay unchanged
    ACCEPTED = "accepted"  # chosen in the preview, about to be copied
    IMPORTED = "imported"
    DUPLICATE = "duplicate"  # same content as a file the app already has
    SKIPPED = "skipped"


@dataclass
class ScanSummary:
    available: bool = True
    imported: int = 0
    new_versions: int = 0
    renamed: int = 0
    missing: int = 0
    returned: int = 0
    proposed: int = 0
    skipped: list[str] = field(default_factory=list)
    # Paths that could not be opened or copied this time. The next scan tries them again.
    unreadable: set[str] = field(default_factory=set)
    # Names of files seen for the first time. The ones the owner accepted were found before.
    found: list[str] = field(default_factory=list)


def file_name_of(row: WatchedFile) -> str:
    return PurePosixPath(row.path).name


def take_in(session: Session, root: Path, path: str, summary: ScanSummary) -> None:
    row = session.scalar(select(WatchedFile).where(WatchedFile.path == path))

    if row is None or row.state not in (
        FileState.OBSERVED,
        FileState.PROPOSED_CHANGED,
        FileState.ACCEPTED,
    ):
        return

    folder = session.get_one(WatchedFolder, 1)
    is_new = row.model_file_id is None

    limit = get_settings().max_upload_bytes

    # Checked on the listed size, so an impossible file is never copied at all.
    if row.size_bytes == 0 or row.size_bytes > limit:
        _skip(row, "The file is empty." if row.size_bytes == 0 else "The file is too large.")
        return

    # Until the owner accepted the first preview, new files are only proposed.
    if is_new and row.state != FileState.ACCEPTED and folder.preview_accepted_at is None:
        if row.state == FileState.OBSERVED:
            summary.found.append(file_name_of(row))

        row.state = FileState.PROPOSED
        summary.proposed += 1
        return

    try:
        with open_inside(root, path) as stream:
            stored = library.store_file(session, stream, limit)
            status = os.fstat(stream.fileno())
    except DomainError as error:
        _skip(row, error.detail)
        return

    # Written to while we copied it: wait for the next stable moment.
    if (status.st_size, status.st_mtime_ns) != (row.size_bytes, row.mtime_ns):
        row.size_bytes = status.st_size
        row.mtime_ns = status.st_mtime_ns
        row.unchanged_since = utc_now()
        return

    previous_sha256 = row.sha256
    row.sha256 = stored.sha256

    if not is_new:
        row.state = FileState.IMPORTED

        if previous_sha256 != stored.sha256:
            _queue(session, row, stored.id, stored.size_bytes, row.model_id)
            summary.new_versions += 1
    elif not _take_over_renamed(session, row, summary):
        is_first_read = previous_sha256 is None
        _take_in_new(session, row, stored.id, stored.size_bytes, summary, is_first_read)


def _skip(row: WatchedFile, note: str) -> None:
    """Shown in the folder's status; tried again only when the file changes."""
    row.state = FileState.SKIPPED
    row.note = note


def _take_over_renamed(session: Session, row: WatchedFile, summary: ScanSummary) -> bool:
    """A file with the content of a vanished one is that file under its new name."""
    old = session.scalar(
        select(WatchedFile)
        .where(
            WatchedFile.sha256 == row.sha256,
            WatchedFile.id != row.id,
            WatchedFile.model_file_id.is_not(None),
            WatchedFile.absent_scans > 0,
        )
        .limit(1)
    )

    if old is None:
        return False

    row.model_id = old.model_id
    row.model_file_id = old.model_file_id
    row.state = FileState.IMPORTED
    # It brings no model of its own to the group it was accepted in.
    row.group_key = old.group_key
    row.group_name = old.group_name
    row.added_model_id = old.added_model_id
    row.note = f"Renamed from {old.path}"

    if old.missing_since is not None and old.model_file_id is not None:
        # Its new place is the one entry about this.
        library.mark_file_missing(session, old.model_file_id, False, record_event=False)

    _record_new_place(session, old, row)
    session.delete(old)
    summary.renamed += 1

    return True


def _record_new_place(session: Session, old: WatchedFile, new: WatchedFile) -> None:
    name = file_name_of(new)
    model = history.model_item(session, new.model_id) if new.model_id else None
    words = history_text.file_moved(APP, model, name, old_path=old.path, new_path=new.path)
    history.log(
        session,
        APP,
        "file.moved",
        words.sentence,
        words.detail,
        target=LinkedItem("file", new.model_file_id, name) if new.model_file_id else None,
        changes={"path": change(old.path, new.path)},
        outcome=ActivityOutcome.SEEN,
        items=words.items,
    )


def _take_in_new(
    session: Session,
    row: WatchedFile,
    stored_file_id: UUID,
    size: int,
    summary: ScanSummary,
    is_first_read: bool,
) -> None:
    known = session.scalar(
        select(ImportRecord)
        .where(
            ImportRecord.stored_file_id == stored_file_id,
            ImportRecord.status != ImportStatus.CANCELLED,
        )
        .order_by(ImportRecord.id)
        .limit(1)
    )

    if known is not None:
        row.state = FileState.DUPLICATE
        row.note = f"Same content as “{known.file_name}”"
        # A later save of this file is then a new version of that model, not a new model.
        row.model_id = row.model_id or known.model_id
        return

    model_id = row.model_id
    starts_model = False

    # The files of one accepted group share one new model.
    if model_id is None and row.group_key is not None:
        new_model = NewModel(name=row.group_name or "", file_name=file_name_of(row))
        # The owner accepted the group. ``watched_acceptance`` writes the entry.
        created = library.create_model(session, OWNER, new_model, record_event=False)
        model_id = created.model_id
        row.added_model_id = model_id
        starts_model = True

        for member in session.scalars(
            select(WatchedFile).where(WatchedFile.group_key == row.group_key)
        ):
            member.model_id = model_id

    # Files from the preview were announced with it.
    if row.state == FileState.OBSERVED and is_first_read:
        summary.found.append(file_name_of(row))

    row.state = FileState.IMPORTED
    is_grouped = row.group_key is not None and is_first_read
    _queue(
        session,
        row,
        stored_file_id,
        size,
        model_id,
        grouped=is_grouped,
        starts_model=starts_model,
    )
    summary.imported += 1


def _queue(
    session: Session,
    row: WatchedFile,
    stored_file_id: UUID,
    size: int,
    model_id: UUID | None,
    *,
    grouped: bool = False,
    starts_model: bool = False,
) -> None:
    waiting = session.scalar(
        select(ImportRecord)
        .where(
            ImportRecord.watched_path == row.path,
            ImportRecord.model_file_id.is_(None),
            ImportRecord.question.is_not(None),
        )
        .with_for_update()
    )

    # The owner has not said where the earlier save goes: the newer one takes its place.
    if waiting is not None:
        waiting.stored_file_id = stored_file_id
        waiting.size_bytes = size
        waiting.question = None
        pipeline.queue_parsing(session, waiting)
        return

    record = ImportRecord(
        batch_id=new_id(),
        source="watched",
        file_name=file_name_of(row),
        stored_file_id=stored_file_id,
        size_bytes=size,
        role=FileRole.MODEL,
        status=ImportStatus.QUEUED,
        target_kind=ImportTargetKind.MODEL if model_id else ImportTargetKind.NEW_MODEL,
        target_model_id=model_id,
        # Confirmed as one group; a later change of the same file is asked about again.
        grouped=grouped,
        starts_model=starts_model,
        watched_path=row.path,
    )
    session.add(record)
    session.flush()
    pipeline.queue_parsing(session, record)
