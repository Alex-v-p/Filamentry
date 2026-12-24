"""Whether the folder that is there now is the one that Filamentry knows.

``docs/design/D3.md``, "Another disk". The answer comes from the list of files alone: nothing is
read or changed before it is known.
"""

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.core.ids import new_id
from filamentry.imports.folder_reading import Listing
from filamentry.imports.models import WatchedFile, WatchedFolder
from filamentry.imports.watched_states import (
    ABSENT_SCANS_BEFORE_MISSING,
    CURRENT_CONTENT,
    FileState,
)


class FolderState(StrEnum):
    NOT_SCANNED = "not_scanned"
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"  # out of reach, or empty while files were known
    OTHER_DISK = "other_disk"  # waits until the owner says that this is the right folder
    CHECKING = "checking"  # the owner said so; the first check of that disk isn't done yet


def state_of(session: Session, folder: WatchedFolder, listing: Listing | None) -> FolderState:
    """``AVAILABLE`` when the check can go on; every other state changes nothing about files."""
    if listing is None:
        return FolderState.UNAVAILABLE

    known = _known_files(session)
    has_added_files = any(file.model_file_id is not None for file in known)

    # Also when all that is left are copies: they were in the folder, and now nothing is.
    if known and not listing.files:
        return FolderState.UNAVAILABLE

    if folder.root_identity in (None, listing.identity):
        return FolderState.AVAILABLE

    # The identity holds the device number, which some file systems hand out again at every mount.
    # So another number is only a reason to ask when the files don't prove that it is the same
    # folder. Without a file that was added there is no proof.
    if has_added_files and listing.is_complete and _are_all_in_place(known, listing):
        return FolderState.AVAILABLE

    return FolderState.OTHER_DISK


def _known_files(session: Session) -> Collection[WatchedFile]:
    """Files that should be in the folder: added to the library, or known to be a copy."""
    return session.scalars(
        select(WatchedFile).where(
            or_(WatchedFile.model_file_id.is_not(None), WatchedFile.state.in_(CURRENT_CONTENT)),
            WatchedFile.missing_since.is_(None),
            # A gone file whose import waits for an answer is never called missing.
            WatchedFile.absent_scans < ABSENT_SCANS_BEFORE_MISSING,
            WatchedFile.state != FileState.FORGOTTEN,
            ~WatchedFile.is_displaced,
        )
    ).all()


def _are_all_in_place(known: Collection[WatchedFile], listing: Listing) -> bool:
    return all(listing.files.get(file.path) == (file.size_bytes, file.mtime_ns) for file in known)


@dataclass
class OfflineFiles:
    """Known files whose own file system isn't there, and the folders the status names for them."""

    paths: set[str] = field(default_factory=set)
    told_mounts: list[str] = field(default_factory=list)


def offline_files(session: Session, listing: Listing) -> OfflineFiles:
    """Known files on a file system of their own, such as a share, that isn't there now.

    ``docs/design/D3.md``, "Offline", for a part of the folder: these files can't be checked, so
    none of them counts as gone.

    The same file system is there unless its folder has nothing at all in it. Anything else in that
    place, also an ordinary folder, counts as that file system under another number when it has one
    of the known files. A mount point that was removed altogether is not listed here, so its files
    are reported as missing.

    ASSUMPTION(watched-other-share): D3 has a question about another disk for a whole folder only.
    Another file system in a subfolder therefore leaves the files of the earlier one as they were,
    for as long as it is there, and its own files are taken in as new ones. Once the earlier one is
    back, the files of the other one stay as they were too, without a line in the status. A swap
    that keeps every number isn't noticed, see ``identity_of``.
    """
    known: defaultdict[tuple[str, str], list[WatchedFile]] = defaultdict(list)
    rows = session.scalars(
        select(WatchedFile).where(
            WatchedFile.missing_since.is_(None),
            WatchedFile.state != FileState.FORGOTTEN,
            ~WatchedFile.is_displaced,
        )
    )

    for row in rows:
        for mount, identity in row.mount_points.items():
            known[mount, identity].append(row)

    present: defaultdict[str, list[list[WatchedFile]]] = defaultdict(list)
    away: defaultdict[str, list[list[WatchedFile]]] = defaultdict(list)

    for (mount, identity), files in known.items():
        if mount not in listing.folders:
            continue

        if listing.mounts.get(mount) == identity:
            is_there = mount not in listing.empty_folders
        else:
            is_there = any(file.path in listing.files for file in files)

        (present if is_there else away)[mount].append(files)

    offline = OfflineFiles()

    for mount, groups in sorted(away.items()):
        offline.paths.update(file.path for files in groups for file in files)

        # A file system that was here before the absent one is back: the absent one was only
        # there for a while, and a line about it would never go away.
        first_present = min(map(_first_added, present[mount]), default=None)

        if first_present is None or any(_first_added(files) < first_present for files in groups):
            offline.told_mounts.append(mount)

    return offline


def _first_added(files: Collection[WatchedFile]) -> str:
    """Sorts by when the first of these files joined the library; none of them sorts last.

    The library's file IDs are in the order of time, and a moved file keeps its own.
    """
    return min((str(file.model_file_id) for file in files if file.model_file_id), default="~")


def mounts_of_gone_file(row: WatchedFile, listing: Listing) -> dict[str, str]:
    """The file systems the file was on, by the numbers they have now.

    Only for a file that is really gone, so each of them is there. One whose mount point was removed
    is remembered, because it may come back.
    """
    removed = {
        mount: identity
        for mount, identity in row.mount_points.items()
        if mount not in listing.folders
    }

    return removed | listing.mounts_around(row.path)


def offline_note(listing: Listing, mount: str) -> str:
    """One line for the folder's status."""
    is_mounted = mount in listing.mounts and mount not in listing.empty_folders
    reason = "files of another disk cannot be reached" if is_mounted else "cannot be reached"

    return f"{mount} ({reason})"


def ask_about_disk(folder: WatchedFolder, identity: str | None) -> None:
    """Opens a question about this disk, unless it is open already. None closes any question."""
    if folder.other_identity == identity:
        return

    folder.other_identity = identity
    folder.disk_question_id = new_id() if identity else None


def set_state(folder: WatchedFolder, state: FolderState, now: datetime) -> None:
    if folder.state != state:
        folder.state = state
        folder.state_since = now
