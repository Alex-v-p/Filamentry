"""A subfolder on a disk of its own, such as a share inside the watched folder.

``docs/design/D3.md``, "Another disk or share in a subfolder". Such a subfolder has the rules of
"Another disk" and "Offline" by itself. While it waits for its disk or for an answer, no file in it
is read, marked missing or changed, and the rest of the folder is checked as usual. An ordinary
subfolder has no record here and follows the normal rules.

A swap that keeps every number isn't noticed, see ``identity_of``.
"""

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.ids import new_id
from filamentry.imports.folder_reading import Listing
from filamentry.imports.models import WatchedFile, WatchedSubfolder
from filamentry.imports.watched_alerts import LostReason, keep_alert
from filamentry.imports.watched_disk import known_files, proves_same_disk


class SubfolderState(StrEnum):
    AVAILABLE = "available"
    EMPTY = "empty"  # empty while files were known; "It really is empty"
    UNREACHABLE = "unreachable"  # it is there but can't be read; only "Try again"
    OTHER_DISK = "other_disk"  # "Yes, use this folder"
    GONE = "gone"  # the subfolder itself isn't there; "Yes, it's gone"
    CHECKING = "checking"  # answered; the next check looks at it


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


def lost_subfolders(session: Session) -> Sequence[str]:
    """Their paths, each with a "/" at the end."""
    return session.scalars(
        select(WatchedSubfolder.path)
        .where(WatchedSubfolder.state.in_(LOST_STATES))
        .order_by(WatchedSubfolder.path)
    ).all()


def check_subfolders(
    session: Session, listing: Listing, folder_name: str, now: datetime
) -> set[str]:
    """Settles every share against this list, and returns those of which nothing may be looked at.

    Call before the list changes anything about files.
    """
    records = {record.path: record for record in session.scalars(select(WatchedSubfolder))}
    lost: set[str] = set()

    # Outer ones first: what is inside a share that waits, waits with it.
    for path in sorted(records.keys() | listing.mounts.keys()):
        if path.startswith(tuple(lost)):
            continue

        record = records.get(path) or WatchedSubfolder(
            path=path, state=SubfolderState.AVAILABLE, disk=None
        )
        state = _state_of(session, record, listing, is_new=path not in records)

        if state is None:
            # An ordinary folder, or nothing at all: the normal rules.
            keep_alert(session, record, folder_name, None, now)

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
            keep_alert(session, record, folder_name, reason, now)
        else:
            # What can't be read says nothing about its disk.
            if not listing.is_unreadable(path):
                record.disk = listing.mounts.get(path)

            keep_alert(session, record, folder_name, None, now)

    return lost


def _state_of(
    session: Session, record: WatchedSubfolder, listing: Listing, *, is_new: bool
) -> SubfolderState | None:
    """What the share is now. None: it needs no record (any more)."""
    path = record.path
    current = listing.mounts.get(path)
    known = [file for file in known_files(session) if file.path.startswith(path)]

    if listing.is_unreadable(path):
        return SubfolderState.UNREACHABLE if known else SubfolderState.AVAILABLE

    if path not in listing.folders:
        was_own_disk = record.disk is not None or record.state in LOST_STATES

        if record.is_gone_confirmed or not (known and was_own_disk):
            return None

        return SubfolderState.GONE

    record.is_gone_confirmed = False
    has_files = any(file.startswith(path) for file in listing.files)

    # It was an ordinary folder at the last good check and is one now.
    if current is None and record.disk is None:
        return None

    if not is_new and current == record.disk:
        is_emptied = bool(known) and path in listing.empty_folders

        if not is_emptied:
            record.is_empty_confirmed = False

        is_waiting = is_emptied and not record.is_empty_confirmed

        return SubfolderState.EMPTY if is_waiting else SubfolderState.AVAILABLE

    # A new share: there is nothing that another disk could stand in for.
    if not _was_ever_known(session, path):
        return SubfolderState.AVAILABLE

    if known and not has_files:
        return SubfolderState.EMPTY

    is_complete = not any(place.startswith(path) for place in listing.unreadable)

    if is_complete and proves_same_disk(known, listing):
        return SubfolderState.AVAILABLE if current else None

    # An empty ordinary folder with nothing left to protect.
    if current is None and not known and not has_files:
        return None

    return SubfolderState.OTHER_DISK


def _was_ever_known(session: Session, path: str) -> bool:
    in_it = select(WatchedFile.id).where(WatchedFile.path.startswith(path, autoescape=True))

    return session.scalar(in_it.limit(1)) is not None


def _set_state(record: WatchedSubfolder, state: SubfolderState, current: str | None) -> None:
    """A new question ID whenever the question, or the disk it is about, changes."""
    other_disk = current if state in LOST_STATES else None

    if (record.state, record.other_disk) != (state, other_disk):
        record.question_id = new_id() if state in _ASKING_STATES else None

    record.state = state
    record.other_disk = other_disk
