"""Reading a folder for the first look: a copy of every file, one file per job.

Uploads are read in the same lane, so between two files of a large folder they get their turn.
"""

import errno
import logging
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import FilesUnreachableError
from filamentry.core.jobs import (
    Job,
    JobCancelled,
    JobContext,
    JobReleased,
    JobStatus,
    enqueue,
    is_lost_run,
)
from filamentry.core.settings import get_settings
from filamentry.imports.folder_reading import (
    Listing,
    content_hash,
    identity_of,
    is_unreadable,
    open_inside,
    read_folder,
)
from filamentry.imports.folders import left_out, look_store, taking_over
from filamentry.imports.folders.bringing import check_content
from filamentry.imports.folders.facts import FileFacts, FileKind, LookFacts, facts_of
from filamentry.imports.folders.models import FirstLook, Folder
from filamentry.imports.folders.schemas import FirstLookState
from filamentry.imports.gate import RefusalCode, Refused
from filamentry.imports.known_models import load_models
from filamentry.imports.models import WatchedFile
from filamentry.imports.parsing import reader
from filamentry.imports.parsing.types import ParseLimits, ParseRefused
from filamentry.imports.watched import STABLE_AFTER
from filamentry.imports.watched_disk import FolderState, set_state
from filamentry.imports.watched_known import import_of
from filamentry.imports.watched_scope import FolderGone, is_in, lock_chosen, root_of
from filamentry.imports.watched_states import FileState
from filamentry.imports.watched_subfolders import check_subfolders
from filamentry.library import service as library
from filamentry.library.contracts import FileRole

logger = logging.getLogger(__name__)

READ_JOB = "imports.first_look"
# The folder can't be reached, or the disk of Filamentry is full.
TRY_AGAIN_AFTER = timedelta(minutes=1)


def queue_reading(session: Session, folder_id: UUID, run_after: datetime | None = None) -> None:
    enqueue(
        session,
        READ_JOB,
        {"folder_id": str(folder_id)},
        dedupe_key=f"{READ_JOB}:{folder_id}",
        run_after=run_after,
    )


def has_job(session: Session, kind: str, folder_id: UUID) -> bool:
    active = (JobStatus.QUEUED, JobStatus.RUNNING)
    found = exists().where(Job.dedupe_key == f"{kind}:{folder_id}", Job.status.in_(active))

    return bool(session.scalar(select(found)))


def read_job(context: JobContext, payload: dict[str, Any]) -> None:
    folder_id = UUID(payload["folder_id"])
    factory = context.session_factory

    try:
        with unit_of_work(factory) as session:
            look = look_store.load(session, folder_id)

            if look is None or look.state != FirstLookState.READING:
                return

            is_listed = look.files_total is not None

        if not is_listed:
            _list_files(factory, folder_id)
        else:
            _read_next(context, folder_id)
    except FolderGone:
        return


def _locked(session: Session, folder_id: UUID) -> tuple[Folder, FirstLook]:
    folder = lock_chosen(session, folder_id)
    look = look_store.load(session, folder_id, lock=True)

    if look is None or look.state != FirstLookState.READING:
        raise FolderGone

    return folder, look


# --- 1. What is there -----------------------------------------------------------------------------


def _list_files(factory: sessionmaker[Session], folder_id: UUID) -> None:
    with unit_of_work(factory) as session:
        folder, _ = _locked(session, folder_id)

    location = get_settings().watched_dir
    listing = read_folder(location, folder.path, folder_id=folder_id, apart=folder.skips)
    now = utc_now()

    with unit_of_work(factory) as session:
        folder, look = _locked(session, folder_id)

        facts = look_store.facts_in(look)

        # Empty after files were read: the folder below a share that isn't connected now.
        if listing is None or (facts.files and not listing.files):
            _wait_for_folder(session, folder, now)
            return

        set_state(folder, FolderState.AVAILABLE, now)
        folder.root_identity = listing.identity
        folder.skipped_links = listing.links[:200]
        folder.other_files = len(listing.other_files)
        folder.last_check_at = now
        listing.block(check_subfolders(session, listing, folder, now))
        _forget_changed(session, folder_id, listing, facts)
        facts.unreadable, facts.unreadable_count = [], 0
        facts.add_unreadable(listing.unreadable)
        look_store.save_facts(look, facts)
        look.files_read = len(facts.files)
        look.files_total = look.files_read + _add_rows(session, folder_id, listing, now)
        # A file that is still being copied changes in this time, and is left for the first check.
        queue_reading(session, folder_id, now + STABLE_AFTER)


def _wait_for_folder(session: Session, folder: Folder, now: datetime) -> None:
    set_state(folder, FolderState.UNAVAILABLE, now)
    folder.last_check_at = now
    queue_reading(session, folder.id, now + TRY_AGAIN_AFTER)


def _forget_changed(session: Session, folder_id: UUID, listing: Listing, facts: LookFacts) -> None:
    """The folder is listed again because it was connected again. What was read stays when its
    place, size and time are the same; the rest is read again."""
    rows = {
        row.path: row
        for row in session.scalars(
            select(WatchedFile).where(is_in(folder_id), ~WatchedFile.is_displaced)
        )
    }
    changed = {
        path
        for path in facts.files
        if not listing.may_hold(path)
        and (
            path not in rows
            or listing.files.get(path) != (rows[path].size_bytes, rows[path].mtime_ns)
        )
    }

    # Without its first file, the same file at another place counts by itself.
    while copies := {
        path
        for path, file in facts.files.items()
        if file.same_as in changed and path not in changed
    }:
        changed |= copies

    for path in changed:
        del facts.files[path]

    is_unread = {
        path
        for path, row in rows.items()
        if row.state == FileState.OBSERVED and row.model_file_id is None
    }
    again = [rows[path] for path in sorted((changed | is_unread) & rows.keys())]
    look_store.take_back_copies(session, again)

    for row in again:
        row.state = FileState.OBSERVED

        if row.path not in listing.files:
            session.delete(row)

    session.flush()


def _add_rows(session: Session, folder_id: UUID, listing: Listing, now: datetime) -> int:
    """How many files have to be read. Those of a folder inside this one are known already."""
    known = {
        row.path: row
        for row in session.scalars(
            select(WatchedFile).where(is_in(folder_id), ~WatchedFile.is_displaced)
        )
    }
    to_read = 0

    for path, (size, mtime_ns) in listing.files.items():
        row = known.get(path)

        if row is None:
            row = WatchedFile(folder_id=folder_id, path=path, state=FileState.OBSERVED)
            session.add(row)
        elif row.state != FileState.OBSERVED or row.model_file_id is not None:
            continue

        row.size_bytes = size
        row.mtime_ns = mtime_ns
        row.unchanged_since = now
        to_read += 1

    return to_read


# --- 2. One file ----------------------------------------------------------------------------------


def _read_next(context: JobContext, folder_id: UUID) -> None:
    factory = context.session_factory

    with unit_of_work(factory) as session:
        folder, look = _locked(session, folder_id)
        row = session.scalars(
            select(WatchedFile)
            .where(
                is_in(folder_id),
                WatchedFile.state == FileState.OBSERVED,
                WatchedFile.model_file_id.is_(None),
                ~WatchedFile.is_displaced,
                ~WatchedFile.is_gone,
            )
            .order_by(WatchedFile.path)
            .limit(1)
        ).first()

        if row is None:
            _finish(session, folder, look)
            return

        top = root_of(folder)

        identity = None if top is None else identity_of(top)

        if identity is None:
            _wait_for_folder(session, folder, utc_now())
            return

        # Connected again, or another disk. Nothing was added yet, so there is nothing to ask: what
        # is there now is listed again.
        if identity != folder.root_identity:
            look.files_total = None
            queue_reading(session, folder_id)
            return

        set_state(folder, FolderState.AVAILABLE, utc_now())

        try:
            role = _copy(session, look, row)
        except OSError as error:
            is_no_place = error.errno in (errno.ENOSPC, errno.EDQUOT)

            if is_no_place or isinstance(error, FilesUnreachableError):
                queue_reading(session, folder_id, utc_now() + TRY_AGAIN_AFTER)
                return

            if is_unreadable(error):
                _note_unreadable(session, look, row)
                queue_reading(session, folder_id)
                return

            role = None

        if role is None:
            _pass_over(session, look, row)
            queue_reading(session, folder_id)
            return

        path, row_id = row.path, row.id
        size = row.size_bytes
        stored_path = (
            library.stored_file_path(session, row.stored_file_id) if row.stored_file_id else None
        )
        first_copy = _first_copy(session, folder_id, row)
        known = (
            import_of(session, row.stored_file_id, None) if row.stored_file_id is not None else None
        )

    if known is not None or first_copy is not None:
        facts = FileFacts(
            size_bytes=size,
            kind=FileKind.SHAPE if role is FileRole.MODEL else FileKind.SIDE,
            same_as=first_copy,
            is_known=known is not None,
        )
    elif role is FileRole.MODEL and stored_path is not None:
        facts = _parsed_facts(context, stored_path, path, size)
    else:
        facts = FileFacts(size_bytes=size, kind=FileKind.SIDE)

    with unit_of_work(factory) as session:
        _, look = _locked(session, folder_id)
        row = session.get(WatchedFile, row_id)

        # Read by another worker meanwhile.
        if row is None or row.state != FileState.OBSERVED:
            return

        if known is not None:
            row.state = FileState.DUPLICATE
            row.model_id = known.model_id
            library.release_file(session, look_store.HOLDER, row.id)
        else:
            row.state = FileState.PROPOSED

        found = look_store.facts_in(look)
        found.files[path] = facts
        look_store.save_facts(look, found)
        look.files_read += 1
        queue_reading(session, folder_id)


def _copy(session: Session, look: FirstLook, row: WatchedFile) -> FileRole | None:
    """The role of a file that has a copy now. None: it takes no part in this look."""
    location = get_settings().watched_dir
    limit = get_settings().max_upload_bytes

    if row.size_bytes == 0 or row.size_bytes > limit:
        is_empty = row.size_bytes == 0
        refusal = (
            Refused(RefusalCode.EMPTY)
            if is_empty
            else Refused(RefusalCode.TOO_BIG, limit=limit, measured=row.size_bytes)
        )
        _turn_down(session, row, refusal)

        return None

    with open_inside(location, row.path) as stream:
        if not _is_unchanged(stream.fileno(), row):
            return None

        try:
            role = check_content(stream, row.path)
        except Refused as refusal:
            _turn_down(session, row, refusal)

            return None

        if _was_left_out(session, look, row):
            row.state = FileState.LEFT_OUT

            return None

        with session.begin_nested() as attempt:
            stored = library.store_file(session, stream, limit)

            if not _is_unchanged(stream.fileno(), row):
                attempt.rollback()

                return None

        row.sha256 = stored.sha256
        row.stored_file_id = stored.id
        library.hold_file(session, stored.id, look_store.HOLDER, row.id)

    return role


def _was_left_out(session: Session, look: FirstLook, row: WatchedFile) -> bool:
    """Of a folder inside this one that this one replaces, or of the same folder before."""
    replaced = taking_over.replaced_folders(session, look_store.choices_in(look))
    lists = [
        folder_id
        for folder_id in (look.folder_id, *(folder.id for folder in replaced))
        if left_out.count(session, folder_id)
    ]

    if not lists:
        return False

    sha256 = content_hash(get_settings().watched_dir, row.path)

    return any(left_out.is_left_out(session, folder_id, sha256) for folder_id in lists)


def _is_unchanged(descriptor: int, row: WatchedFile) -> bool:
    status = os.fstat(descriptor)

    return (status.st_size, status.st_mtime_ns) == (row.size_bytes, row.mtime_ns)


def _turn_down(session: Session, row: WatchedFile, refusal: Refused) -> None:
    row.state = FileState.SKIPPED
    row.note = refusal.detail
    left_out.turn_down(session, get_settings().watched_dir, row, refusal)


def _pass_over(session: Session, look: FirstLook, row: WatchedFile) -> None:
    """A file that went away, or changes, is a new file at the first check after this."""
    if row.state == FileState.OBSERVED:
        session.delete(row)

    look.files_total = max((look.files_total or 0) - 1, look.files_read)


def _note_unreadable(session: Session, look: FirstLook, row: WatchedFile) -> None:
    """The owner is told. The checks after this try it again, as a new file."""
    facts = look_store.facts_in(look)
    facts.add_unreadable([row.path])
    look_store.save_facts(look, facts)
    session.delete(row)


def _first_copy(session: Session, folder_id: UUID, row: WatchedFile) -> str | None:
    return session.scalars(
        select(WatchedFile.path)
        .where(
            is_in(folder_id),
            WatchedFile.sha256 == row.sha256,
            WatchedFile.state == FileState.PROPOSED,
            WatchedFile.id != row.id,
        )
        .order_by(WatchedFile.path)
        .limit(1)
    ).first()


def _parsed_facts(context: JobContext, stored_path: Path, path: str, size: int) -> FileFacts:
    """Read in the limited process of the reader. Its pictures are made when it is added."""
    derived = get_settings().derived_dir / "imports"
    derived.mkdir(parents=True, exist_ok=True)
    not_read = FileFacts(size_bytes=size, kind=FileKind.NOT_READ)

    with tempfile.TemporaryDirectory(dir=derived, prefix="look-") as working:
        try:
            parsed = reader.read_file(
                stored_path,
                path.rpartition("/")[2],
                Path(working),
                ParseLimits(max_file_bytes=get_settings().max_upload_bytes),
                while_waiting=context.report_progress,
            )
        except ParseRefused:
            return not_read
        except JobCancelled, JobReleased:
            raise
        except Exception as error:
            if is_lost_run(error) or context.attempt < 2:
                raise

            logger.exception("A file could not be read for the first look")

            return not_read

    return facts_of(size, path, parsed)


# --- 3. Ready -------------------------------------------------------------------------------------


def _finish(session: Session, folder: Folder, look: FirstLook) -> None:
    facts = look_store.facts_in(look)
    _mark_known_shapes(session, facts)
    look_store.save_facts(look, facts)
    now = utc_now()
    look.state = FirstLookState.WAITING
    look.finished_at = now
    folder.last_good_check_at = now


def _mark_known_shapes(session: Session, facts: LookFacts) -> None:
    """A model that is there has this shape, so the owner is asked where the file belongs."""
    known = {shape for model in load_models(session) for shape in model.shapes}

    for file in facts.files.values():
        file.looks_known = bool(known.intersection(file.shapes))
