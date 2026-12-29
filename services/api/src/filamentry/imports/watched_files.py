"""Taking one stable watched file into the library and queueing its reading."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.clock import utc_now
from filamentry.core.errors import DiskFullError, DomainError
from filamentry.core.ids import new_id
from filamentry.core.settings import get_settings
from filamentry.imports import pipeline, watched_known, watched_moves, watched_versions
from filamentry.imports.contracts import ImportStatus, ImportTargetKind
from filamentry.imports.folder_reading import Listing, open_inside
from filamentry.imports.folders import bringing, left_out
from filamentry.imports.folders.drops import Drops
from filamentry.imports.folders.models import Folder
from filamentry.imports.gate import RefusalCode, Refused
from filamentry.imports.models import ImportRecord, WatchedFile, WatchedFolder
from filamentry.imports.watched_scope import is_in
from filamentry.imports.watched_states import FileState, file_name_of
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, NewModel, StoredFileInfo


@dataclass
class ScanSummary:
    # False when another scan was busy, so this one did nothing.
    did_run: bool = True
    available: bool = True
    imported: int = 0
    new_versions: int = 0
    renamed: int = 0
    missing: int = 0
    returned: int = 0
    proposed: int = 0
    skipped: list[str] = field(default_factory=list)
    # Places that got bytes the app already had, also an earlier version of their own file. A gone
    # file can have turned up there.
    copied_to: set[str] = field(default_factory=set)
    # Paths that could not be opened or copied this time. The next scan tries them again.
    unreadable: set[str] = field(default_factory=set)
    # What is there and can't be read because of the owner's folder: a folder with a "/" at the end.
    without_access: set[str] = field(default_factory=set)
    # Which new files of this check belong together. Only for a chosen folder.
    drops: Drops = field(default_factory=Drops)


def take_in(
    session: Session, root: Path, listing: Listing, path: str, summary: ScanSummary
) -> None:
    row = session.scalar(
        select(WatchedFile).where(
            is_in(listing.folder_id), WatchedFile.path == path, ~WatchedFile.is_displaced
        )
    )

    if row is None or row.state not in (
        FileState.OBSERVED,
        FileState.PROPOSED_CHANGED,
        FileState.ACCEPTED,
    ):
        return

    chosen = None if listing.folder_id is None else session.get_one(Folder, listing.folder_id)
    is_new = row.model_file_id is None

    limit = get_settings().max_upload_bytes

    # Checked on the listed size, so an impossible file is never copied at all.
    if row.size_bytes == 0 or row.size_bytes > limit:
        _skip(row, "The file is empty." if row.size_bytes == 0 else "The file is too large.")

        if chosen is not None:
            is_empty = row.size_bytes == 0
            code = RefusalCode.EMPTY if is_empty else RefusalCode.TOO_BIG
            refusal = (
                Refused(code) if is_empty else Refused(code, limit=limit, measured=row.size_bytes)
            )
            left_out.turn_down(session, root, row, refusal)

        return

    # Until the owner accepted the first preview, new files are only proposed.
    if chosen is None and is_new and _is_only_proposed(session, row):
        if row.state == FileState.OBSERVED:
            row.is_untold = True

        row.state = FileState.PROPOSED
        summary.proposed += 1
        return

    try:
        with open_inside(root, path) as stream:
            if chosen is not None:
                bringing.check_content(stream, path)

            stored = library.store_file(session, stream, limit)
            status = os.fstat(stream.fileno())
    except DomainError as error:
        if isinstance(error, DiskFullError) and chosen is not None and chosen.automatic:
            raise

        _skip(row, error.detail)

        if isinstance(error, Refused):
            left_out.turn_down(session, root, row, error)

        return

    # Written to while we copied it: wait for the next stable moment.
    if (status.st_size, status.st_mtime_ns) != (row.size_bytes, row.mtime_ns):
        row.size_bytes = status.st_size
        row.mtime_ns = status.st_mtime_ns
        row.unchanged_since = utc_now()
        row.seen_sha256 = None
        return

    # An answer that is just being saved may give this file its place in the library. Locked before
    # the row changes, in the same order as that answer does.
    waiting = watched_moves.lock_waiting_imports(session, path)
    session.refresh(row)

    previous_sha256 = row.sha256
    previous_stored_file_id = row.stored_file_id
    row.sha256 = stored.sha256
    row.stored_file_id = stored.id

    # Saved again without a change while its import waits.
    if any(record.stored_file_id == stored.id for record in waiting):
        watched_moves.release_path(session, path, keep_stored_file_id=stored.id)
        row.state = FileState.IMPORTED
        return

    is_known = watched_known.import_of(session, stored.id, row.model_id) is not None

    if row.model_file_id is not None:
        if previous_sha256 == stored.sha256:
            # Saved again without a change, also while it holds an earlier version.
            is_earlier = watched_versions.is_earlier_version(session, row, stored.id)
            row.state = FileState.DUPLICATE if is_earlier else FileState.IMPORTED
            return

        if watched_known.is_back(session, row, stored.id):
            row.state = FileState.IMPORTED
            return

        if not is_known:
            row.state = FileState.IMPORTED

            if chosen is not None:
                if chosen.automatic:
                    watched_known.displace(session, row, previous_sha256, previous_stored_file_id)

                bringing.bring_in(session, chosen, row, stored, summary.drops)
            else:
                _queue(session, row, stored.id, stored.size_bytes, row.model_id)

            summary.new_versions += 1
            return

        if previous_sha256 is not None and previous_stored_file_id is not None:
            before = watched_versions.Content(previous_stored_file_id, previous_sha256)
            now = watched_versions.Content(stored.id, stored.sha256)

            if watched_versions.keeps_its_place(
                session, root, listing, row, before, now, summary.copied_to
            ):
                watched_versions.keep_as_earlier_version(session, row, stored.id)
                # A gone file can have been renamed over it.
                summary.copied_to.add(path)
                return

        # Bytes of another file: this place isn't that of the library file any more.
        watched_known.displace(session, row, previous_sha256, previous_stored_file_id)
    elif waiting and is_known and previous_sha256 is not None:
        # The same for a file whose import still waits for its place in the library.
        watched_known.displace(session, row, previous_sha256, previous_stored_file_id)

    is_changed = previous_sha256 != stored.sha256

    # In a part that could not be read there may be a second new file, or the old one after all.
    if listing.is_complete and watched_moves.follow(session, root, listing, row):
        summary.renamed += 1
    elif not is_changed or not watched_versions.take_back(
        session, root, listing, row, stored.id, summary.copied_to
    ):
        is_first_read = previous_sha256 is None
        _take_in_new(session, chosen, row, stored, summary, is_first_read)

    if row.state == FileState.DUPLICATE and is_changed:
        summary.copied_to.add(path)


def _is_only_proposed(session: Session, row: WatchedFile) -> bool:
    location = session.get_one(WatchedFolder, 1)

    return row.state != FileState.ACCEPTED and location.preview_accepted_at is None


def _skip(row: WatchedFile, note: str) -> None:
    """Shown in the folder's status; tried again only when the file changes."""
    row.state = FileState.SKIPPED
    row.note = note


def _take_in_new(
    session: Session,
    chosen: Folder | None,
    row: WatchedFile,
    stored: StoredFileInfo,
    summary: ScanSummary,
    is_first_read: bool,
) -> None:
    stored_file_id = stored.id
    known = watched_known.import_of(session, stored_file_id, row.model_id)

    if known is not None:
        row.state = FileState.DUPLICATE
        row.note = f"Same content as “{known.file_name}”"
        # It is listed with the model of these bytes, and a later save of this file is then a new
        # version of that model, not a new model. The model of earlier bytes says nothing about
        # these; only a file that was never read before can have one from its accepted group.
        row.model_id = known.model_id or (row.model_id if is_first_read else None)
        # An import of what was here before no longer finds its file at this path.
        watched_moves.release_path(session, row.path, keep_stored_file_id=stored_file_id)
        return

    if chosen is not None:
        is_unseen = row.state == FileState.OBSERVED and is_first_read

        if bringing.bring_in(session, chosen, row, stored, summary.drops):
            row.is_untold = is_unseen and not chosen.automatic
            summary.imported += 1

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
        row.is_untold = True

    row.state = FileState.IMPORTED
    is_grouped = row.group_key is not None and is_first_read
    _queue(
        session,
        row,
        stored_file_id,
        stored.size_bytes,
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
