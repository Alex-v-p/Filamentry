"""The watched folder: a read-only root that is scanned, never written to and never trusted blindly.

A file is taken once its size and time stayed the same between two scans. Links are never
followed. A root that looks gone changes nothing.
"""

import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import APP, ActivityOutcome
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import DomainError
from filamentry.core.jobs import JobCancelled, JobReleased
from filamentry.core.settings import get_settings
from filamentry.imports import history, history_text, watched_acceptance, watched_known
from filamentry.imports.folder_reading import Listing, identity_of, read_root
from filamentry.imports.models import WatchedFile, WatchedFolder
from filamentry.imports.watched_disk import (
    FolderState,
    ask_about_disk,
    mounts_of_gone_file,
    offline_files,
    offline_note,
    set_state,
    state_of,
)
from filamentry.imports.watched_files import ScanSummary, take_in
from filamentry.imports.watched_moves import lock_waiting_imports, waiting_paths
from filamentry.imports.watched_states import ABSENT_SCANS_BEFORE_MISSING, FileState, file_name_of
from filamentry.library import service as library

logger = logging.getLogger(__name__)

# Two scans right after each other would not prove that a copy has finished.
STABLE_AFTER = timedelta(seconds=10)
MAX_LISTED_SKIPPED = 200
_SCAN_LOCK = func.hashtextextended("imports.watched_scan", 0)


def folder_name() -> str:
    """As the history calls it: never the whole path, which says where it is on the server."""
    return get_settings().watched_dir.name or "watched"


def lock_folder(session: Session) -> WatchedFolder:
    """The single folder row; holding it keeps a scan and an answer of the owner apart."""
    session.execute(
        insert(WatchedFolder)
        .values(id=1, state=FolderState.NOT_SCANNED, skipped=[])
        .on_conflict_do_nothing()
    )

    return session.get_one(WatchedFolder, 1, with_for_update=True)


@contextmanager
def _only_scan(factory: sessionmaker[Session]) -> Iterator[bool]:
    """Whether no other scan is busy. If so, none can start until the end of the block.

    Two scans at once would count one absence twice, or apply a list that is no longer true. The
    lock belongs to a connection of its own, because a scan has many transactions.
    """
    with factory() as session:
        engine = session.get_bind().engine

    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        is_only_scan = bool(connection.scalar(select(func.pg_try_advisory_lock(_SCAN_LOCK))))

        try:
            yield is_only_scan
        finally:
            if is_only_scan:
                connection.execute(select(func.pg_advisory_unlock(_SCAN_LOCK)))


def scan(
    factory: sessionmaker[Session],
    now: datetime | None = None,
    between_files: Callable[[], None] = lambda: None,
) -> ScanSummary:
    """One incremental pass, or nothing when another one is busy: the next minute has a new one."""
    with _only_scan(factory) as is_only_scan:
        if not is_only_scan:
            return ScanSummary(did_run=False)

        return _scan(factory, now, between_files)


def _scan(
    factory: sessionmaker[Session], now: datetime | None, between_files: Callable[[], None]
) -> ScanSummary:
    """Observes, copies what is stable, then notes what disappeared."""
    now = now or utc_now()
    root = get_settings().watched_dir
    listing = read_root(root)
    summary = ScanSummary()

    with unit_of_work(factory) as session:
        folder = lock_folder(session)

        state = state_of(session, folder, listing)

        if listing is None or state is not FolderState.AVAILABLE:
            summary.available = False
            _stop_at(session, folder, listing, state, now)

            return summary

        offline = offline_files(session, listing)
        listing.offline.update(offline.paths)
        candidates = _observe(session, folder, listing, now)
        summary.skipped = [
            *(offline_note(listing, mount) for mount in offline.told_mounts),
            *listing.skipped,
        ]

    try:
        is_same_disk = _take_in_all(factory, root, listing, candidates, summary, between_files)
    except JobCancelled, JobReleased:
        # The files taken in so far stay, and no later scan counts them as found.
        with unit_of_work(factory) as session:
            _record_found_files(session)

        raise

    # After every file was read, so that the order of the files doesn't matter.
    if is_same_disk and listing.is_complete:
        for path in watched_known.copies_to_follow(factory, summary.copied_to):
            with unit_of_work(factory) as session:
                lock_folder(session)
                is_new_copy = path in summary.copied_to
                summary.renamed += watched_known.follow_copy(session, root, path, is_new_copy)

    with unit_of_work(factory) as session:
        folder = lock_folder(session)

        if is_same_disk:
            _note_missing(session, listing, now, summary)
            watched_acceptance.record_added_models(session, folder_name(), summary.unreadable)
            _finish_scan(session, folder, now, summary)
        else:
            summary.available = False

        _record_found_files(session)

    return summary


def _take_in_all(
    factory: sessionmaker[Session],
    root: Path,
    listing: Listing,
    paths: Sequence[str],
    summary: ScanSummary,
    between_files: Callable[[], None],
) -> bool:
    """False when the disk was changed on the way: the list is no longer about these files."""
    for path in paths:
        between_files()

        if identity_of(root) != listing.identity:
            return False

        try:
            with unit_of_work(factory) as session:
                lock_folder(session)
                take_in(session, root, listing, path, summary)
        except OSError, DomainError:
            logger.warning("A watched file could not be read", exc_info=True)
            summary.unreadable.add(path)

    return True


def _stop_at(
    session: Session,
    folder: WatchedFolder,
    listing: Listing | None,
    state: FolderState,
    now: datetime,
) -> None:
    """Remembers why the check stopped. Nothing about the files changes."""
    # Only a folder that was read before can be lost. One on another disk can be read, so it isn't.
    is_lost = state is FolderState.UNAVAILABLE and folder.last_successful_scan_at is not None

    if is_lost and not folder.loss_recorded:
        words = history_text.folder_out_of_reach(folder_name())
        history.log(
            session,
            APP,
            "folder.unavailable",
            words.sentence,
            words.detail,
            target_type="watched_folder",
            outcome=ActivityOutcome.FAILED,
        )
        folder.loss_recorded = True

    if listing is not None and state is FolderState.OTHER_DISK:
        ask_about_disk(folder, listing.identity)
    else:
        ask_about_disk(folder, None)

    set_state(folder, state, now)
    folder.last_scan_at = now


def _observe(session: Session, folder: WatchedFolder, listing: Listing, now: datetime) -> list[str]:
    """Updates what is known per path and returns the paths that are ready to be copied."""
    # The known disk is back, so the question about the other one is gone at once, and an answer
    # that arrives during this check confirms nothing.
    if folder.state == FolderState.OTHER_DISK:
        set_state(folder, FolderState.CHECKING, now)

    folder.root_identity = listing.identity
    ask_about_disk(folder, None)
    in_place = select(WatchedFile).where(~WatchedFile.is_displaced)
    rows = {row.path: row for row in session.scalars(in_place)}
    ready = []

    for path, (size, mtime_ns) in listing.files.items():
        row = rows.get(path)

        if row is None:
            session.add(
                WatchedFile(
                    path=path,
                    size_bytes=size,
                    mtime_ns=mtime_ns,
                    unchanged_since=now,
                    state=FileState.OBSERVED,
                    mount_points=listing.mounts_around(path),
                )
            )
            continue

        row.absent_scans = 0
        row.is_gone = False
        row.mount_points = listing.mounts_around(path)

        if (row.size_bytes, row.mtime_ns) != (size, mtime_ns):
            row.size_bytes = size
            row.mtime_ns = mtime_ns
            row.unchanged_since = now
            row.seen_sha256 = None

            if row.state in (FileState.PROPOSED, FileState.PROPOSED_CHANGED):
                row.state = FileState.PROPOSED_CHANGED
            elif row.state == FileState.FORGOTTEN:
                _start_afresh(row)
            elif row.state != FileState.ACCEPTED:
                row.state = FileState.OBSERVED
        elif row.state == FileState.ACCEPTED or (
            row.state in (FileState.OBSERVED, FileState.PROPOSED_CHANGED)
            and now - row.unchanged_since >= STABLE_AFTER
        ):
            ready.append(path)

    # Gone, so that its new place can be recognised in this check already. The absence is only
    # counted when the check is completed.
    for path, row in rows.items():
        if _is_absent(listing, path):
            row.is_gone = True
            row.mount_points = mounts_of_gone_file(row, listing)

    # Meshes before sliced files, so a project exists when its export is matched.
    return sorted(ready, key=lambda path: (path.lower().endswith(("gcode", "gcode.3mf")), path))


def _start_afresh(row: WatchedFile) -> None:
    """Other content where a forgotten file was: a new file, not a new version of that one."""
    row.state = FileState.OBSERVED
    row.sha256 = None
    row.stored_file_id = None
    row.seen_sha256 = None
    row.model_id = None
    row.model_file_id = None


def _note_missing(session: Session, listing: Listing, now: datetime, summary: ScanSummary) -> None:
    """Counts one absence per completed check, and only where the file could have been seen."""
    # An answer that is just being saved may give a file its place in the library. All of these are
    # locked before any row is read or changed, in the same order as that answer does.
    displaced_ids = session.scalars(select(WatchedFile.id).where(WatchedFile.is_displaced)).all()
    waiting = lock_waiting_imports(
        session,
        *(path for path in waiting_paths(session) if _is_absent(listing, path)),
        displaced_ids=displaced_ids,
    )
    still_waiting = {record.displaced_file_id or record.watched_path for record in waiting}
    looked_for = select(WatchedFile).where(WatchedFile.state != FileState.FORGOTTEN)

    for row in session.scalars(looked_for).all():
        if row.is_displaced:
            # It is gone, whatever is at its path now, unless that part can't be looked at.
            if listing.may_hold(row.path):
                continue
        else:
            if row.path in listing.files:
                # Other content that isn't read yet may be another file's.
                is_read = row.state != FileState.OBSERVED

                if is_read and row.missing_since is not None and row.model_file_id is not None:
                    library.mark_file_missing(session, row.model_file_id, False)
                    row.missing_since = None
                    summary.returned += 1

                continue

            if not _is_absent(listing, row.path):
                continue

        row.absent_scans += 1

        if row.absent_scans < ABSENT_SCANS_BEFORE_MISSING:
            continue

        if row.model_file_id is None:
            # Never added, so there is nothing to keep, unless something still needs it: the history
            # the model that was made for it, and a waiting import its file, which may turn up
            # elsewhere.
            place = row.id if row.is_displaced else row.path

            if row.added_model_id is None and place not in still_waiting:
                session.delete(row)
        elif row.missing_since is None:
            library.mark_file_missing(session, row.model_file_id, True)
            row.missing_since = now
            summary.missing += 1


def _is_absent(listing: Listing, path: str) -> bool:
    return path not in listing.files and not listing.may_hold(path)


def _finish_scan(
    session: Session, folder: WatchedFolder, now: datetime, summary: ScanSummary
) -> None:
    if folder.loss_recorded:
        words = history_text.folder_reached_again(folder_name())
        history.log(
            session,
            APP,
            "folder.available",
            words.sentence,
            words.detail,
            target_type="watched_folder",
            outcome=ActivityOutcome.SEEN,
        )

    folder.loss_recorded = False
    set_state(folder, FolderState.AVAILABLE, now)
    folder.last_scan_at = now
    folder.last_successful_scan_at = now
    folder.skipped = summary.skipped[:MAX_LISTED_SKIPPED]


def _record_found_files(session: Session) -> None:
    """Tells of every new file that wasn't told of yet, also by a check that was killed.

    Changed, moved, missing and returned files have entries of their own.
    """
    session.flush()
    rows = session.scalars(
        select(WatchedFile).where(WatchedFile.is_untold).order_by(WatchedFile.path)
    ).all()

    if not rows:
        return

    names = [file_name_of(row) for row in rows]
    waiting = sum(row.state == FileState.PROPOSED for row in rows)

    for row in rows:
        row.is_untold = False

    words = history_text.files_found(folder_name(), names)
    history.log(
        session,
        APP,
        "scan.completed",
        words.sentence,
        words.detail,
        facts={"files": len(names), "waiting": waiting},
        outcome=ActivityOutcome.SEEN,
    )
