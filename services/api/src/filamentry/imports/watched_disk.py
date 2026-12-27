"""Whether the folder that is there now is the one that Filamentry knows.

``docs/design/D3.md``, "Another disk". The answer comes from the list of files alone: nothing is
read or changed before it is known.
"""

from collections.abc import Collection
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.ids import new_id
from filamentry.imports.folder_reading import Listing
from filamentry.imports.folders.models import Folder
from filamentry.imports.models import WatchedFile, WatchedSubfolder
from filamentry.imports.watched_scope import AnyFolder, id_of, is_in
from filamentry.imports.watched_states import (
    ABSENT_SCANS_BEFORE_MISSING,
    CURRENT_CONTENT,
    FileState,
)


class FolderState(StrEnum):
    NOT_SCANNED = "not_scanned"
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"  # out of reach, or empty while files were known
    EMPTY = "empty"  # the last of the two, for a chosen folder: "It really is empty"
    OTHER_DISK = "other_disk"  # waits until the owner says that this is the right folder
    CHECKING = "checking"  # the owner said so; the first check of that disk isn't done yet
    RESTS = "rests"  # only the whole location: the owner chose folders, so it is never read again


def state_of(session: Session, folder: AnyFolder, listing: Listing | None) -> FolderState:
    """``AVAILABLE`` when the check can go on; every other state changes nothing about files."""
    if listing is None:
        return FolderState.UNAVAILABLE

    known = known_files(session, id_of(folder))

    is_known_identity = folder.root_identity in (None, listing.identity)

    # Also when all that is left are copies: they were in the folder, and now nothing is. A share
    # inside the folder explains its own files, and has its own question. Not when the folder around
    # it is another one too: then the folder itself is out of reach.
    is_empty = not listing.files and bool(known)

    if is_empty and (not is_known_identity or _are_unexplained(session, known, listing)):
        if not isinstance(folder, Folder):
            return FolderState.UNAVAILABLE

        # The answer was about the disk that was there then.
        if not (folder.is_empty_confirmed and is_known_identity):
            return FolderState.EMPTY

    if is_known_identity:
        return FolderState.AVAILABLE

    # The identity holds the device number, which some file systems hand out again at every mount.
    # So another number is only a reason to ask when the files don't prove that it is the same
    # folder. Without a file that was added there is no proof.
    if listing.is_complete and proves_same_disk(known, listing):
        return FolderState.AVAILABLE

    return FolderState.OTHER_DISK


def known_files(session: Session, folder_id: UUID | None) -> Collection[WatchedFile]:
    """Files that should be in the folder: added to the library, or known to be a copy."""
    return [file for file in files_in_place(session, folder_id) if is_known(file)]


def is_known(file: WatchedFile) -> bool:
    return file.model_file_id is not None or file.state in CURRENT_CONTENT


def files_in_place(session: Session, folder_id: UUID | None) -> Collection[WatchedFile]:
    """Every file that was there when it could last be looked at, also one that was left out."""
    return session.scalars(
        select(WatchedFile).where(
            is_in(folder_id),
            WatchedFile.missing_since.is_(None),
            # A gone file whose import waits for an answer is never called missing.
            WatchedFile.absent_scans < ABSENT_SCANS_BEFORE_MISSING,
            WatchedFile.state != FileState.FORGOTTEN,
            ~WatchedFile.is_displaced,
        )
    ).all()


def proves_same_disk(known: Collection[WatchedFile], listing: Listing) -> bool:
    """Every known file is where it was, unchanged. Without a file that was added: no proof."""
    has_added_files = any(file.model_file_id is not None for file in known)

    return has_added_files and are_unchanged(known, listing)


def are_unchanged(files: Collection[WatchedFile], listing: Listing) -> bool:
    return all(listing.files.get(file.path) == (file.size_bytes, file.mtime_ns) for file in files)


def _are_unexplained(session: Session, known: Collection[WatchedFile], listing: Listing) -> bool:
    """Whether some known file isn't under a share.

    It doesn't matter what became of that share: ``watched_subfolders.py`` settles it, and keeps its
    record until the files are counted as missing.
    """
    of_folder = select(WatchedSubfolder.path).where(
        WatchedSubfolder.folder_id.is_not_distinct_from(listing.folder_id)
    )
    shares = (*session.scalars(of_folder), *listing.mounts)

    return any(not file.path.startswith(shares) for file in known)


def ask_about_disk(folder: AnyFolder, identity: str | None) -> None:
    """Opens a question about this disk, unless it is open already. None closes any question."""
    if folder.other_identity == identity:
        return

    folder.other_identity = identity
    folder.disk_question_id = new_id() if identity else None


def set_state(folder: AnyFolder, state: FolderState, now: datetime) -> None:
    if folder.state != state:
        folder.state = state
        folder.state_since = now
