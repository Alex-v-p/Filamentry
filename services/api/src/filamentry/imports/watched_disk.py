"""Whether the folder that is there now is the one that Filamentry knows.

``docs/design/D3.md``, "Another disk". The answer comes from the list of files alone: nothing is
read or changed before it is known.
"""

from collections import defaultdict
from collections.abc import Collection
from datetime import datetime
from enum import StrEnum

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.imports.folder_reading import Listing
from filamentry.imports.models import WatchedFile, WatchedFolder
from filamentry.imports.watched_states import CURRENT_CONTENT, FileState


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

    if has_added_files and not listing.files:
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
            WatchedFile.state != FileState.FORGOTTEN,
        )
    ).all()


def _are_all_in_place(known: Collection[WatchedFile], listing: Listing) -> bool:
    return all(listing.files.get(file.path) == (file.size_bytes, file.mtime_ns) for file in known)


def unmounted_folders(session: Session, listing: Listing) -> list[str]:
    """Folders that were on a file system of their own, such as a share, which isn't there now.

    ``docs/design/D3.md``, "Offline", for a part of the folder: its files can't be checked, so
    nothing under it counts as gone. That is a folder that is empty, or one that is an ordinary
    folder again and has none of the known files. A mount point that was removed altogether is not
    one, so its files are reported as missing.
    """
    known_below: defaultdict[str, list[str]] = defaultdict(list)
    rows = session.scalars(
        select(WatchedFile).where(
            WatchedFile.missing_since.is_(None), WatchedFile.state != FileState.FORGOTTEN
        )
    )

    for row in rows:
        for mount in row.mount_points:
            known_below[mount].append(row.path)

    unmounted = []

    for mount, paths in sorted(known_below.items()):
        if mount not in listing.folders:
            continue

        is_empty = not any(path.startswith(mount) for path in listing.files)
        is_ordinary_again = mount not in listing.mounts and listing.files.keys().isdisjoint(paths)

        if is_empty or is_ordinary_again:
            unmounted.append(mount)

    return unmounted


def set_state(folder: WatchedFolder, state: FolderState, now: datetime) -> None:
    if folder.state != state:
        folder.state = state
        folder.state_since = now
