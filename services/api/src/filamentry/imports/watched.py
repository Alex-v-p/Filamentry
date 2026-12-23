"""The watched folder: a read-only root that is scanned, never written to and never trusted blindly.

A file is taken once its size and time stayed the same between two scans. Links are never
followed. A root that looks gone changes nothing.
"""

import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import APP, ActivityEvent, ActivityOutcome
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.errors import DomainError
from filamentry.core.ids import new_id
from filamentry.core.settings import get_settings
from filamentry.imports import pipeline
from filamentry.imports.contracts import ImportStatus, ImportTargetKind
from filamentry.imports.models import ImportRecord, WatchedFile, WatchedFolder
from filamentry.library import service as library
from filamentry.library.contracts import FileRole, NewModel

logger = logging.getLogger(__name__)

# Two scans right after each other would not prove that a copy has finished.
STABLE_AFTER = timedelta(seconds=10)
# Missing only after it was gone in two scans in a row, so a rename in progress is not reported.
ABSENT_SCANS_BEFORE_MISSING = 2
WATCHED_SUFFIXES = (".stl", ".3mf", ".gcode")
MAX_LISTED_SKIPPED = 200


class FolderState(StrEnum):
    NOT_SCANNED = "not_scanned"
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"


class FileState(StrEnum):
    OBSERVED = "observed"  # waiting to stay unchanged
    PROPOSED = "proposed"  # in the first preview
    ACCEPTED = "accepted"  # chosen in the preview, about to be copied
    IMPORTED = "imported"
    DUPLICATE = "duplicate"  # same content as a file the app already has
    SKIPPED = "skipped"


@dataclass(frozen=True)
class Listing:
    identity: str
    files: dict[str, tuple[int, int]]  # path -> size, modification time in ns
    skipped: list[str]
    unreadable_folders: list[str]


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

    def changed(self) -> bool:
        return any(
            (
                self.imported,
                self.new_versions,
                self.renamed,
                self.missing,
                self.returned,
                self.proposed,
            )
        )


def read_root(root: Path) -> Listing | None:
    """Every candidate file under the root, or None when the root itself cannot be read."""
    try:
        status = root.stat()
        entries = list(os.scandir(root))
    except OSError:
        return None

    listing = Listing(f"{status.st_dev}:{status.st_ino}", {}, [], [])
    _walk(entries, "", listing)

    return listing


def _walk(entries: list[os.DirEntry[str]], prefix: str, listing: Listing) -> None:
    for entry in sorted(entries, key=lambda item: item.name):
        relative = f"{prefix}{entry.name}"

        if entry.name.startswith("."):
            continue

        try:
            if entry.is_symlink():
                listing.skipped.append(f"{relative} (a link, not followed)")
            elif entry.is_dir(follow_symlinks=False):
                _walk(list(os.scandir(entry.path)), f"{relative}/", listing)
            elif entry.is_file(follow_symlinks=False) and entry.name.lower().endswith(
                WATCHED_SUFFIXES
            ):
                status = entry.stat(follow_symlinks=False)
                listing.files[relative] = (status.st_size, status.st_mtime_ns)
        except OSError:
            listing.skipped.append(f"{relative} (cannot be read)")

            if entry.is_dir(follow_symlinks=False):
                listing.unreadable_folders.append(f"{relative}/")


@contextmanager
def open_inside(root: Path, relative: str) -> Iterator[BinaryIO]:
    """Opens a file for reading only when it really lies inside the root."""
    path = root / relative

    if not path.resolve().is_relative_to(root.resolve()):
        raise OSError("The path leads outside the watched folder.")

    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)

    with os.fdopen(descriptor, "rb") as stream:
        yield stream


def lock_folder(session: Session) -> WatchedFolder:
    """The single folder row; holding it keeps two scans from working at once."""
    folder = session.get(WatchedFolder, 1, with_for_update=True)

    if folder is None:
        folder = WatchedFolder(id=1, state=FolderState.NOT_SCANNED, skipped=[])
        session.add(folder)
        session.flush()

    return folder


def scan(factory: sessionmaker[Session], now: datetime | None = None) -> ScanSummary:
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
        try:
            with unit_of_work(factory) as session:
                lock_folder(session)
                _take_in(session, root, path, summary)
        except OSError, DomainError:
            logger.warning("A watched file could not be read", exc_info=True)

    with unit_of_work(factory) as session:
        folder = lock_folder(session)
        _note_missing(session, listing, now, summary)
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
        _record_folder(
            session,
            "folder.unavailable",
            "The watched folder is unavailable. Nothing was changed.",
            ActivityOutcome.FAILED,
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

            if row.state != FileState.ACCEPTED:
                row.state = FileState.OBSERVED
        elif row.state == FileState.ACCEPTED or (
            row.state == FileState.OBSERVED and now - row.unchanged_since >= STABLE_AFTER
        ):
            ready.append(path)

    for path, row in rows.items():
        unreadable = any(path.startswith(prefix) for prefix in listing.unreadable_folders)

        if path not in listing.files and not unreadable:
            row.absent_scans += 1

    # Meshes before sliced files, so a project exists when its export is matched.
    return sorted(ready, key=lambda path: (path.lower().endswith(("gcode", "gcode.3mf")), path))


def _take_in(session: Session, root: Path, path: str, summary: ScanSummary) -> None:
    row = session.scalar(select(WatchedFile).where(WatchedFile.path == path))

    if row is None or row.state not in (FileState.OBSERVED, FileState.ACCEPTED):
        return

    folder = session.get_one(WatchedFolder, 1)
    is_new = row.model_file_id is None

    # Until the owner accepted the first preview, new files are only proposed.
    if is_new and row.state == FileState.OBSERVED and folder.preview_accepted_at is None:
        row.state = FileState.PROPOSED
        summary.proposed += 1
        return

    with open_inside(root, path) as stream:
        stored = library.store_file(session, stream, get_settings().max_upload_bytes)
        status = os.fstat(stream.fileno())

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
        _take_in_new(session, row, stored.id, stored.size_bytes, summary)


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

    if old.missing_since is not None and old.model_file_id is not None:
        library.mark_file_missing(session, old.model_file_id, False)

    row.note = f"Renamed from {old.path}"
    session.delete(old)
    summary.renamed += 1

    return True


def _take_in_new(
    session: Session, row: WatchedFile, stored_file_id: UUID, size: int, summary: ScanSummary
) -> None:
    known = session.scalar(
        select(ImportRecord.file_name)
        .where(
            ImportRecord.stored_file_id == stored_file_id,
            ImportRecord.status != ImportStatus.CANCELLED,
        )
        .limit(1)
    )

    if known is not None:
        row.state = FileState.DUPLICATE
        row.note = f"Same content as “{known}”"
        return

    model_id = row.model_id

    # The files of one accepted group share one new model.
    if model_id is None and row.group_key is not None:
        model_id = library.create_model(session, APP, NewModel(name=row.group_name or "")).model_id

        for member in session.scalars(
            select(WatchedFile).where(WatchedFile.group_key == row.group_key)
        ):
            member.model_id = model_id

    row.state = FileState.IMPORTED
    _queue(session, row, stored_file_id, size, model_id)
    summary.imported += 1


def _queue(
    session: Session, row: WatchedFile, stored_file_id: UUID, size: int, model_id: UUID | None
) -> None:
    record = ImportRecord(
        batch_id=new_id(),
        source="watched",
        file_name=row.path.rsplit("/", 1)[-1],
        stored_file_id=stored_file_id,
        size_bytes=size,
        role=FileRole.MODEL,
        status=ImportStatus.QUEUED,
        target_kind=ImportTargetKind.MODEL if model_id else ImportTargetKind.NEW_MODEL,
        target_model_id=model_id,
        # Confirmed as one group; a later change of the same file is asked about again.
        grouped=row.group_key is not None and row.model_file_id is None,
        watched_path=row.path,
    )
    session.add(record)
    session.flush()
    pipeline.queue_parsing(session, record)


def _note_missing(session: Session, listing: Listing, now: datetime, summary: ScanSummary) -> None:
    for row in list(session.scalars(select(WatchedFile))):
        if row.path in listing.files:
            if row.missing_since is not None and row.model_file_id is not None:
                library.mark_file_missing(session, row.model_file_id, False)
                row.missing_since = None
                summary.returned += 1
        elif row.absent_scans >= ABSENT_SCANS_BEFORE_MISSING:
            if row.model_file_id is None:
                # Never imported, so there is nothing to keep.
                session.delete(row)
            elif row.missing_since is None:
                library.mark_file_missing(session, row.model_file_id, True)
                row.missing_since = now
                summary.missing += 1


def _finish_scan(
    session: Session, folder: WatchedFolder, now: datetime, summary: ScanSummary
) -> None:
    if folder.state == FolderState.UNAVAILABLE:
        _record_folder(session, "folder.available", "The watched folder is available again.")

    folder.state = FolderState.AVAILABLE
    folder.last_scan_at = now
    folder.last_successful_scan_at = now
    folder.skipped = summary.skipped[:MAX_LISTED_SKIPPED]

    if summary.changed():
        parts = [
            (summary.imported, "new"),
            (summary.new_versions, "changed"),
            (summary.renamed, "renamed"),
            (summary.missing, "missing"),
            (summary.returned, "back"),
            (summary.proposed, "waiting for your review"),
        ]
        counted = ", ".join(f"{count} {label}" for count, label in parts if count)
        _record_folder(session, "scan.completed", f"Watched folder scanned: {counted}")


def _record_folder(
    session: Session,
    action: str,
    summary: str,
    outcome: ActivityOutcome = ActivityOutcome.SUCCEEDED,
) -> None:
    activity.record(
        session,
        ActivityEvent(
            actor=APP,
            action=action,
            target_type="watched_folder",
            target_id=None,
            summary=summary,
            outcome=outcome,
        ),
    )
