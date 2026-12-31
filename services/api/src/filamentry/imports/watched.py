"""One check of a watched folder: only read, never written to and never trusted blindly.

A file is taken once its size and time stayed the same between two scans. Links are never
followed. A root that looks gone changes nothing.
"""

import logging
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import APP, ActivityOutcome
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import DomainError
from filamentry.core.jobs import JobCancelled, JobReleased
from filamentry.core.settings import get_settings
from filamentry.imports import (
    automatic,
    history,
    history_text,
    watched_acceptance,
    watched_known,
    watched_versions,
)
from filamentry.imports.folder_reading import (
    Listing,
    identity_of,
    is_unreadable,
    read_folder,
    read_root,
)
from filamentry.imports.folders.models import Folder
from filamentry.imports.folders.names import stem_of, version_in
from filamentry.imports.models import WatchedFile, WatchedFolder
from filamentry.imports.watched_alerts import LostReason, keep_alert
from filamentry.imports.watched_disk import (
    FolderState,
    ask_about_disk,
    set_state,
    state_of,
)
from filamentry.imports.watched_files import ScanSummary, take_in
from filamentry.imports.watched_gone import is_absent, note_missing
from filamentry.imports.watched_scope import (
    AnyFolder,
    FolderGone,
    has_chosen_folders,
    id_of,
    is_in,
    last_good_check_of,
    location_name,
    lock,
    lock_location,
    name_of,
    root_of,
)
from filamentry.imports.watched_states import FileState, file_name_of
from filamentry.imports.watched_subfolders import check_subfolders

logger = logging.getLogger(__name__)

# Two scans right after each other would not prove that a copy has finished.
STABLE_AFTER = timedelta(seconds=10)
MAX_LISTED_SKIPPED = 200


class CheckEnded(Exception):
    """The owner ended the check. What was not looked at yet stays as it was."""


def folder_name() -> str:
    return location_name()


def lock_folder(session: Session) -> WatchedFolder:
    return lock_location(session)


@contextmanager
def only_check(factory: sessionmaker[Session], folder_id: UUID | None) -> Iterator[bool]:
    """Whether no other check of this folder is busy. If so, none can start before the block ends.

    Two scans at once would count one absence twice, or apply a list that is no longer true. The
    lock belongs to a connection of its own, because a scan has many transactions.
    """
    name = f"imports.watched_scan:{folder_id}" if folder_id else "imports.watched_scan"
    key = func.hashtextextended(name, 0)

    with factory() as session:
        engine = session.get_bind().engine

    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        is_only_scan = bool(connection.scalar(select(func.pg_try_advisory_lock(key))))

        try:
            yield is_only_scan
        finally:
            if is_only_scan:
                connection.execute(select(func.pg_advisory_unlock(key)))


def scan(
    factory: sessionmaker[Session],
    now: datetime | None = None,
    between_files: Callable[[], None] = lambda: None,
) -> ScanSummary:
    """The whole location as one folder, only when the owner used it like that: he accepted its
    first look. Never again once he chooses a folder in it, also when he stops watching the last
    one. Without either, nothing is read: he didn't ask to watch everything."""
    with unit_of_work(factory) as session:
        if not _uses_whole_location(session) or has_chosen_folders(session):
            return ScanSummary(did_run=False)

    return check(factory, None, now, between_files)


def _uses_whole_location(session: Session) -> bool:
    location = session.get(WatchedFolder, 1)

    return location is not None and location.preview_accepted_at is not None


def check(
    factory: sessionmaker[Session],
    folder_id: UUID | None,
    now: datetime | None = None,
    between_files: Callable[[], None] = lambda: None,
    *,
    counts_absences: bool = True,
) -> ScanSummary:
    """One incremental pass, or nothing when another one of this folder is busy.

    ``counts_absences`` False: a second look right after a check, for files that had just come. It
    is no second check without a file that is gone.
    """
    with only_check(factory, folder_id) as is_only_check:
        if not is_only_check:
            return ScanSummary(did_run=False)

        try:
            return _scan(factory, folder_id, now, between_files, counts_absences)
        except FolderGone:
            return ScanSummary(did_run=False)


def _lock(session: Session, folder_id: UUID | None) -> AnyFolder:
    """Also ends a check of the whole location that is under way when a folder is chosen."""
    folder = lock(session, folder_id)

    if folder.state == FolderState.RESTS:
        raise FolderGone

    return folder


def _read(folder: AnyFolder, location: Path) -> Listing | None:
    if isinstance(folder, Folder):
        return read_folder(location, folder.path, folder_id=folder.id, apart=folder.skips)

    return read_root(location)


def _scan(
    factory: sessionmaker[Session],
    folder_id: UUID | None,
    now: datetime | None,
    between_files: Callable[[], None],
    counts_absences: bool,
) -> ScanSummary:
    """Observes, copies what is stable, then notes what disappeared."""
    now = now or utc_now()
    root = get_settings().watched_dir
    summary = ScanSummary()

    with unit_of_work(factory) as session:
        folder = _lock(session, folder_id)

    # Without a lock, because a large share takes a while.
    listing = _read(folder, root)

    with unit_of_work(factory) as session:
        folder = _lock(session, folder_id)
        state = state_of(session, folder, listing)

        if listing is None or state is not FolderState.AVAILABLE:
            summary.available = False
            _stop_at(session, folder, listing, state, now)

            return summary

        listing.block(check_subfolders(session, listing, folder, now))
        candidates = _observe(session, folder, listing, now)

        if isinstance(folder, Folder):
            if folder.automatic:
                automatic.resume_watched_groups(session, folder.id, summary.drops)

            folder.files_to_check = len(listing.files)
            folder.files_checked = len(listing.files) - len(candidates)

        summary.skipped = list(listing.skipped)
        summary.without_access.update(listing.unreadable)

    try:
        is_same_disk = _take_in_all(factory, root, listing, candidates, summary, between_files)
    except JobCancelled, JobReleased, CheckEnded:
        # The files taken in so far stay, and no later scan counts them as found.
        with unit_of_work(factory) as session:
            _record_found_files(session, _lock(session, folder_id))

        raise

    # After every file was read, so that the order of the files doesn't matter.
    if is_same_disk and listing.is_complete:
        with unit_of_work(factory) as session:
            _lock(session, folder_id)
            summary.renamed += watched_versions.follow_swapped_versions(session, root, listing)

        for path in watched_known.copies_to_follow(factory, folder_id, summary.copied_to):
            if listing.is_blocked(path):
                continue

            with unit_of_work(factory) as session:
                _lock(session, folder_id)
                is_new_copy = path in summary.copied_to
                summary.renamed += watched_known.follow_copy(
                    session, root, listing, path, is_new_copy
                )

    with unit_of_work(factory) as session:
        folder = _lock(session, folder_id)

        if is_same_disk:
            if counts_absences:
                note_missing(session, listing, now, summary)

            # A file in a share that waits doesn't hold up the entry about the others.
            waits = summary.unreadable | _accepted_in(session, listing)
            watched_acceptance.record_added_models(session, folder_name(), waits)
            _finish_scan(session, folder, listing, now, summary)
        else:
            summary.available = False

        _record_found_files(session, folder)

    if is_same_disk and listing.is_complete and not summary.unreadable:
        with unit_of_work(factory) as session:
            sealed = automatic.seal_watched_groups(session, summary.drops.ids.values())

        for drop_id in sealed:
            with unit_of_work(factory) as session:
                automatic.associate_drop(session, drop_id)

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
    with unit_of_work(factory) as session:
        folder = _lock(session, listing.folder_id)

    for path in paths:
        between_files()
        top = root_of(folder)

        if top is None or identity_of(top) != listing.identity:
            return False

        # A share that was swapped or disconnected on the way: the next check asks about it.
        if any(
            identity_of(root / mount) != identity
            for mount, identity in listing.mounts_around(path).items()
        ):
            continue

        try:
            with unit_of_work(factory) as session:
                _lock(session, listing.folder_id)
                take_in(session, root, listing, path, summary)
        except (OSError, DomainError) as error:
            logger.warning("A watched file could not be read", exc_info=True)
            summary.unreadable.add(path)

            if isinstance(error, OSError) and is_unreadable(error):
                summary.without_access.add(path)

    return True


def _stop_at(
    session: Session,
    folder: AnyFolder,
    listing: Listing | None,
    state: FolderState,
    now: datetime,
) -> None:
    """Remembers why the check stopped. Nothing about the files changes."""
    # Only a folder that was read before can be lost. One on another disk can be read, so it isn't.
    was_read = last_good_check_of(folder) is not None
    is_lost = state in (FolderState.UNAVAILABLE, FolderState.EMPTY) and was_read

    if is_lost and not folder.loss_recorded:
        words = history_text.folder_out_of_reach(name_of(folder))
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

    if listing is not None and state in (FolderState.OTHER_DISK, FolderState.EMPTY):
        ask_about_disk(folder, listing.identity)
    else:
        ask_about_disk(folder, None)

    set_state(folder, state, now)

    if isinstance(folder, Folder):
        folder.last_check_at = now
    else:
        folder.last_scan_at = now

    # Only a folder that was read before has something to lose.
    if was_read:
        is_other_disk = state is FolderState.OTHER_DISK
        reason = LostReason.OTHER_DISK if is_other_disk else LostReason.UNREACHABLE
        keep_alert(session, folder, folder, reason, now)


def _accepted_in(session: Session, listing: Listing) -> set[str]:
    """Files of shares that wait, which were accepted and not copied yet."""
    accepted = select(WatchedFile.path).where(
        is_in(listing.folder_id), WatchedFile.state == FileState.ACCEPTED
    )

    return {path for path in session.scalars(accepted) if listing.is_blocked(path)}


def _observe(session: Session, folder: AnyFolder, listing: Listing, now: datetime) -> list[str]:
    """Updates what is known per path and returns the paths that are ready to be copied."""
    # The known disk is back, so the question about the other one is gone at once, and an answer
    # that arrives during this check confirms nothing.
    if folder.state == FolderState.OTHER_DISK:
        set_state(folder, FolderState.CHECKING, now)

    folder.root_identity = listing.identity

    if isinstance(folder, Folder) and listing.files:
        folder.is_empty_confirmed = False

    ask_about_disk(folder, None)
    keep_alert(session, folder, folder, None, now)
    in_place = select(WatchedFile).where(is_in(listing.folder_id), ~WatchedFile.is_displaced)
    rows = {row.path: row for row in session.scalars(in_place)}
    ready = []

    for path, (size, mtime_ns) in listing.files.items():
        row = rows.get(path)

        if row is None:
            session.add(
                WatchedFile(
                    folder_id=listing.folder_id,
                    path=path,
                    size_bytes=size,
                    mtime_ns=mtime_ns,
                    unchanged_since=now,
                    state=FileState.OBSERVED,
                )
            )
            continue

        row.absent_scans = 0
        row.is_gone = False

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
        if listing.is_blocked(path):
            # Nobody knows whether it is there, so nothing looks for it elsewhere.
            row.is_gone = False
        elif is_absent(listing, path):
            row.is_gone = True

    # Meshes before sliced files, so a project exists when its export is matched.
    if listing.folder_id is None:
        return sorted(ready, key=lambda path: (_is_sliced(path), path))

    return sorted(ready, key=_reading_order)


def _is_sliced(path: str) -> bool:
    return path.lower().endswith(("gcode", "gcode.3mf"))


def _reading_order(path: str) -> tuple[bool, str, int, str]:
    """The versions of one file in their order, the lowest first."""
    return _is_sliced(path), stem_of(path), version_in(path) or 1, path


def _start_afresh(row: WatchedFile) -> None:
    """Other content where a forgotten file was: a new file, not a new version of that one."""
    row.state = FileState.OBSERVED
    row.sha256 = None
    row.stored_file_id = None
    row.seen_sha256 = None
    row.model_id = None
    row.model_file_id = None


def _finish_scan(
    session: Session, folder: AnyFolder, listing: Listing, now: datetime, summary: ScanSummary
) -> None:
    if folder.loss_recorded:
        words = history_text.folder_reached_again(name_of(folder))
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

    if isinstance(folder, Folder):
        folder.last_check_at = now
        folder.last_good_check_at = now
        folder.skipped_links = listing.links[:MAX_LISTED_SKIPPED]
        folder.other_files = len(listing.other_files)
        return

    folder.last_scan_at = now
    folder.last_successful_scan_at = now
    folder.skipped = summary.skipped[:MAX_LISTED_SKIPPED]


def _record_found_files(session: Session, folder: AnyFolder) -> None:
    """Tells of every new file that wasn't told of yet, also by a check that was killed.

    Changed, moved, missing and returned files have entries of their own.
    """
    session.flush()
    rows = session.scalars(
        select(WatchedFile)
        .where(is_in(id_of(folder)), WatchedFile.is_untold)
        .order_by(WatchedFile.path)
    ).all()

    if not rows:
        return

    names = [file_name_of(row) for row in rows]
    waits = (FileState.PROPOSED, FileState.IMPORTED if id_of(folder) else FileState.PROPOSED)
    waiting = sum(row.state in waits for row in rows)

    for row in rows:
        row.is_untold = False

    words = history_text.files_found(name_of(folder), names)
    history.log(
        session,
        APP,
        "scan.completed",
        words.sentence,
        words.detail,
        facts={"files": len(names), "waiting": waiting},
        outcome=ActivityOutcome.SEEN,
    )
