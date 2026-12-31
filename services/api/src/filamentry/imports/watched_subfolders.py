"""A subfolder on a disk of its own, such as a share inside the watched folder.

``docs/design/D3.md``, "Another disk or share in a subfolder". Such a subfolder has the rules of
"Another disk" and "Offline" by itself. While it waits for its disk or for an answer, no file in it
is read, marked missing or changed, and the rest of the folder is checked as usual. An ordinary
subfolder has no record here and follows the normal rules.

A swap that keeps every number isn't noticed, see ``identity_of``.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from filamentry.core.ids import new_id
from filamentry.imports.folder_reading import Listing
from filamentry.imports.models import WatchedFile, WatchedSubfolder
from filamentry.imports.watched_alerts import LostReason, keep_alert
from filamentry.imports.watched_disk import are_unchanged, files_in_place, is_known
from filamentry.imports.watched_scope import AnyFolder, id_of, is_in


class SubfolderState(StrEnum):
    AVAILABLE = "available"
    EMPTY = "empty"  # empty while files were known; "It really is empty"
    UNREACHABLE = "unreachable"  # it is there but can't be read; only "Try again"
    OTHER_DISK = "other_disk"  # "Yes, use this folder"
    GONE = "gone"  # the subfolder itself isn't there; "Yes, it's gone"
    CHECKING = "checking"  # answered; the next checks look at it


LOST_STATES = frozenset(
    {
        SubfolderState.EMPTY,
        SubfolderState.UNREACHABLE,
        SubfolderState.OTHER_DISK,
        SubfolderState.GONE,
    }
)


# "Try again" is all there is for one that can't be read.
_ASKING_STATES = LOST_STATES - {SubfolderState.UNREACHABLE}


def shares_of(folder_id: UUID | None) -> ColumnElement[bool]:
    """For a query on ``WatchedSubfolder``."""
    return WatchedSubfolder.folder_id.is_not_distinct_from(folder_id)


def lost_subfolders(session: Session, folder_id: UUID | None) -> Sequence[str]:
    """Their paths, each with a "/" at the end."""
    return session.scalars(
        select(WatchedSubfolder.path)
        .where(shares_of(folder_id), WatchedSubfolder.state.in_(LOST_STATES))
        .order_by(WatchedSubfolder.path)
    ).all()


def check_subfolders(
    session: Session, listing: Listing, folder: AnyFolder, now: datetime
) -> set[str]:
    """Settles every share against this list, and returns those of which nothing may be looked at.

    Call before the list changes anything about files.
    """
    of_folder = select(WatchedSubfolder).where(shares_of(id_of(folder)))
    records = {record.path: record for record in session.scalars(of_folder)}
    paths = records.keys() | listing.mounts.keys()
    files = files_in_place(session, id_of(folder))
    lost: set[str] = set()

    # Outer ones first: what is inside a share that waits, waits with it.
    for path in sorted(paths):
        if path.startswith(tuple(lost)):
            continue

        record = records.get(path) or WatchedSubfolder(
            folder_id=id_of(folder), path=path, state=SubfolderState.AVAILABLE, disk=None
        )

        if record.is_gone_confirmed and _is_there(listing, path):
            _take_back_gone(records, path)

        inner_shares = tuple(other for other in paths if other != path and other.startswith(path))
        contents = _Contents(
            files=[file for file in files if file.path.startswith(path)],
            inner_shares=inner_shares,
        )
        state = _state_of(session, record, listing, contents)

        if state is None:
            # An ordinary folder, or nothing at all: the normal rules.
            keep_alert(session, record, folder, None, now)

            if path in records:
                session.delete(record)

            continue

        if path not in records:
            session.add(record)

        _set_state(record, state, listing.mounts.get(path))

        if state in LOST_STATES:
            lost.add(path)
            is_other_disk = state is SubfolderState.OTHER_DISK
            reason = LostReason.OTHER_DISK if is_other_disk else LostReason.UNREACHABLE
            keep_alert(session, record, folder, reason, now)
        else:
            # What can't be read, or isn't there, says nothing about its disk.
            if path in listing.folders and not listing.is_unreadable(path):
                record.disk = listing.mounts.get(path)

            keep_alert(session, record, folder, None, now)

    return lost


@dataclass(frozen=True)
class _Contents:
    """What Filamentry has seen in one share."""

    # Also files that were left out or wait to be copied: they are lost just as easily.
    files: Sequence[WatchedFile]
    inner_shares: tuple[str, ...]

    @property
    def has_own_files(self) -> bool:
        """Files of a share inside this one say nothing about this one."""
        return any(not file.path.startswith(self.inner_shares) for file in self.files)

    def are_unchanged_in(self, listing: Listing) -> bool:
        """Files that aren't in the library only count when there is nothing else to compare."""
        compared = [file for file in self.files if is_known(file)] or self.files

        return bool(compared) and are_unchanged(compared, listing)


def _is_there(listing: Listing, path: str) -> bool:
    return path in listing.folders or listing.is_unreadable(path)


def _take_back_gone(records: Mapping[str, WatchedSubfolder], path: str) -> None:
    """It turned up again, so the shares inside it, which went with it, need their own answer."""
    for record in records.values():
        if record.path.startswith(path):
            record.is_gone_confirmed = False


def _state_of(
    session: Session, record: WatchedSubfolder, listing: Listing, contents: _Contents
) -> SubfolderState | None:
    """What the share is now. None: it needs no record (any more)."""
    path = record.path
    current = listing.mounts.get(path)

    if listing.is_unreadable(path):
        return SubfolderState.UNREACHABLE if contents.files else SubfolderState.AVAILABLE

    if path not in listing.folders:
        return _state_without_folder(record, contents)

    # "It really is empty" was about the disk that was there then.
    if current != record.disk:
        record.is_empty_confirmed = False

    has_files = any(file.startswith(path) for file in listing.files)

    # It was an ordinary folder at the last good check and is one now.
    if current is None and record.disk is None:
        is_counting = record.is_empty_confirmed and bool(contents.files) and not has_files

        return SubfolderState.CHECKING if is_counting else None

    if current == record.disk:
        is_emptied = contents.has_own_files and not has_files and path in listing.empty_folders

        if not is_emptied:
            record.is_empty_confirmed = False

        is_waiting = is_emptied and not record.is_empty_confirmed

        return SubfolderState.EMPTY if is_waiting else SubfolderState.AVAILABLE

    # A new share: there is nothing that another disk could stand in for.
    if not _was_ever_known(session, listing.folder_id, path):
        return SubfolderState.AVAILABLE

    if contents.files and not has_files:
        return SubfolderState.EMPTY

    is_complete = not any(place.startswith(path) for place in listing.unreadable)

    if is_complete and contents.are_unchanged_in(listing):
        return SubfolderState.AVAILABLE if current else None

    # An empty ordinary folder with nothing left to protect.
    if current is None and not contents.files and not has_files:
        return None

    return SubfolderState.OTHER_DISK


def _state_without_folder(record: WatchedSubfolder, contents: _Contents) -> SubfolderState | None:
    if not contents.files:
        return None

    # The record stays until the files are counted as missing. Without it, a watched folder that has
    # no other files would look offline.
    is_empty_plain_folder = record.is_empty_confirmed and record.disk is None

    if record.is_gone_confirmed or is_empty_plain_folder:
        return SubfolderState.CHECKING

    return SubfolderState.GONE


def _was_ever_known(session: Session, folder_id: UUID | None, path: str) -> bool:
    in_it = select(WatchedFile.id).where(
        is_in(folder_id), WatchedFile.path.startswith(path, autoescape=True)
    )

    return session.scalar(in_it.limit(1)) is not None


def _set_state(record: WatchedSubfolder, state: SubfolderState, current: str | None) -> None:
    """A new question ID whenever the question, or the disk it is about, changes."""
    other_disk = current if state in LOST_STATES else None

    if (record.state, record.other_disk) != (state, other_disk):
        record.question_id = new_id() if state in _ASKING_STATES else None

    record.state = state
    record.other_disk = other_disk
