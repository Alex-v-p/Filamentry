"""The watched folder: a read-only root that is scanned, never written to and never trusted blindly.

A file is taken once its size and time stayed the same between two scans. Links are never
followed. A root that looks gone changes nothing.
"""

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import APP, ActivityOutcome
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import DomainError
from filamentry.core.settings import get_settings
from filamentry.imports import history, history_text, watched_acceptance
from filamentry.imports.folder_reading import Listing, read_root
from filamentry.imports.models import WatchedFile, WatchedFolder
from filamentry.imports.watched_files import FileState, ScanSummary, take_in
from filamentry.library import service as library

logger = logging.getLogger(__name__)

# Two scans right after each other would not prove that a copy has finished.
STABLE_AFTER = timedelta(seconds=10)
# Missing only after it was gone in two scans in a row, so a rename in progress is not reported.
ABSENT_SCANS_BEFORE_MISSING = 2
MAX_LISTED_SKIPPED = 200


class FolderState(StrEnum):
    NOT_SCANNED = "not_scanned"
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


def folder_name() -> str:
    """As the history calls it: never the whole path, which says where it is on the server."""
    return get_settings().watched_dir.name or "watched"


def lock_folder(session: Session) -> WatchedFolder:
    """The single folder row; holding it keeps two scans from working at once."""
    session.execute(
        insert(WatchedFolder)
        .values(id=1, state=FolderState.NOT_SCANNED, skipped=[])
        .on_conflict_do_nothing()
    )

    return session.get_one(WatchedFolder, 1, with_for_update=True)


def scan(
    factory: sessionmaker[Session],
    now: datetime | None = None,
    between_files: Callable[[], None] = lambda: None,
) -> ScanSummary:
    """One incremental pass: observe, copy what is stable, then note what disappeared."""
    now = now or utc_now()
    root = get_settings().watched_dir
    listing = read_root(root)
    summary = ScanSummary()

    with unit_of_work(factory) as session:
        folder = lock_folder(session)

        if not _is_trustworthy(session, folder, listing):
            summary.available = False
            _set_unavailable(session, folder, now)

            return summary

        assert listing is not None  # noqa: S101 - an unreadable root is never trustworthy
        candidates = _observe(session, folder, listing, now)
        summary.skipped = listing.skipped

    for path in candidates:
        between_files()

        try:
            with unit_of_work(factory) as session:
                lock_folder(session)
                take_in(session, root, path, summary)
        except OSError, DomainError:
            logger.warning("A watched file could not be read", exc_info=True)
            summary.unreadable.add(path)

    with unit_of_work(factory) as session:
        folder = lock_folder(session)
        _note_missing(session, listing, now, summary)
        watched_acceptance.record_added_models(session, folder_name(), summary.unreadable)
        _finish_scan(session, folder, now, summary)

    return summary


def _is_trustworthy(session: Session, folder: WatchedFolder, listing: Listing | None) -> bool:
    known = session.scalar(
        select(func.count())
        .select_from(WatchedFile)
        .where(WatchedFile.model_file_id.is_not(None), WatchedFile.missing_since.is_(None))
    )

    if listing is None:
        return False

    if not known:
        return True

    other_filesystem = folder.root_identity not in (None, listing.identity)

    return bool(listing.files) and not other_filesystem


def _set_unavailable(session: Session, folder: WatchedFolder, now: datetime) -> None:
    if folder.state == FolderState.AVAILABLE:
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

    folder.state = FolderState.UNAVAILABLE
    folder.last_scan_at = now


def _observe(session: Session, folder: WatchedFolder, listing: Listing, now: datetime) -> list[str]:
    """Updates what is known per path and returns the paths that are ready to be copied."""
    folder.root_identity = listing.identity
    rows = {row.path: row for row in session.scalars(select(WatchedFile))}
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
                )
            )
            continue

        row.absent_scans = 0

        if (row.size_bytes, row.mtime_ns) != (size, mtime_ns):
            row.size_bytes = size
            row.mtime_ns = mtime_ns
            row.unchanged_since = now

            if row.state in (FileState.PROPOSED, FileState.PROPOSED_CHANGED):
                row.state = FileState.PROPOSED_CHANGED
            elif row.state != FileState.ACCEPTED:
                row.state = FileState.OBSERVED
        elif row.state == FileState.ACCEPTED or (
            row.state in (FileState.OBSERVED, FileState.PROPOSED_CHANGED)
            and now - row.unchanged_since >= STABLE_AFTER
        ):
            ready.append(path)

    for path, row in rows.items():
        unreadable = any(path.startswith(prefix) for prefix in listing.unreadable_folders)

        if path not in listing.files and not unreadable:
            row.absent_scans += 1

    # Meshes before sliced files, so a project exists when its export is matched.
    return sorted(ready, key=lambda path: (path.lower().endswith(("gcode", "gcode.3mf")), path))


def _note_missing(session: Session, listing: Listing, now: datetime, summary: ScanSummary) -> None:
    for row in list(session.scalars(select(WatchedFile))):
        if row.path in listing.files:
            if row.missing_since is not None and row.model_file_id is not None:
                library.mark_file_missing(session, row.model_file_id, False)
                row.missing_since = None
                summary.returned += 1
        elif row.absent_scans >= ABSENT_SCANS_BEFORE_MISSING:
            if row.model_file_id is None:
                # Never imported, so there is nothing to keep, except what the history still needs.
                if row.added_model_id is None:
                    session.delete(row)
            elif row.missing_since is None:
                library.mark_file_missing(session, row.model_file_id, True)
                row.missing_since = now
                summary.missing += 1


def _finish_scan(
    session: Session, folder: WatchedFolder, now: datetime, summary: ScanSummary
) -> None:
    # "Again" is only true for a folder that was read before.
    if folder.state == FolderState.UNAVAILABLE and folder.last_successful_scan_at is not None:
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

    folder.state = FolderState.AVAILABLE
    folder.last_scan_at = now
    folder.last_successful_scan_at = now
    folder.skipped = summary.skipped[:MAX_LISTED_SKIPPED]

    # Changed, moved, missing and returned files have entries of their own.
    if summary.found:
        words = history_text.files_found(folder_name(), summary.found)
        history.log(
            session,
            APP,
            "scan.completed",
            words.sentence,
            words.detail,
            facts={"files": len(summary.found), "waiting": summary.proposed},
            outcome=ActivityOutcome.SEEN,
        )
