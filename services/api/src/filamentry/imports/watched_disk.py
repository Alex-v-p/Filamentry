"""Whether the folder that is there now is the one that Filamentry knows.

``docs/design/D3.md``, "Another disk". The answer comes from the list of files alone: nothing is
read or changed before it is known.
"""

from collections.abc import Collection
from datetime import datetime
from enum import StrEnum

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from filamentry.core.ids import new_id
from filamentry.imports.folder_reading import Listing
from filamentry.imports.models import WatchedFile, WatchedFolder, WatchedSubfolder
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

    known = known_files(session)

    # Also when all that is left are copies: they were in the folder, and now nothing is. A share
    # inside the folder that isn't there explains its own files, and has its own question.
    if not listing.files and _are_unexplained(session, known, listing):
        return FolderState.UNAVAILABLE

    if folder.root_identity in (None, listing.identity):
        return FolderState.AVAILABLE

    # The identity holds the device number, which some file systems hand out again at every mount.
    # So another number is only a reason to ask when the files don't prove that it is the same
    # folder. Without a file that was added there is no proof.
    if listing.is_complete and proves_same_disk(known, listing):
        return FolderState.AVAILABLE

    return FolderState.OTHER_DISK


def known_files(session: Session) -> Collection[WatchedFile]:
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


def proves_same_disk(known: Collection[WatchedFile], listing: Listing) -> bool:
    """Every known file is where it was, unchanged. Without a file that was added: no proof."""
    has_added_files = any(file.model_file_id is not None for file in known)

    return has_added_files and all(
        listing.files.get(file.path) == (file.size_bytes, file.mtime_ns) for file in known
    )


def _are_unexplained(session: Session, known: Collection[WatchedFile], listing: Listing) -> bool:
    """Whether some known file isn't under a share whose folder is still there."""
    shares = tuple(
        path
        for path in session.scalars(
            select(WatchedSubfolder.path).where(WatchedSubfolder.disk.is_not(None))
        )
        if path in listing.folders
    )

    return any(not file.path.startswith(shares) for file in known)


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
