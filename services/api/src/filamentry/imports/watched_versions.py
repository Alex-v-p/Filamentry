"""A watched file that goes back to an earlier version of itself.

``docs/design/D3.md``, "Known bytes in a folder never make an import": its place still holds a
version of the same part, so the file stays the library file it is and nothing is missing. It is
only listed under "Already in your library". When its last bytes turned up in another place, the
file moved there, and it is followed like any other.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.imports.contracts import ImportStatus
from filamentry.imports.folder_reading import Listing, content_hash
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.watched_known import displace
from filamentry.imports.watched_moves import release_path, take_over
from filamentry.imports.watched_states import FileState
from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef

_UNREAD_STATES = (FileState.OBSERVED, FileState.PROPOSED_CHANGED, FileState.ACCEPTED)


@dataclass(frozen=True)
class Content:
    """Bytes that the app has."""

    stored_file_id: UUID
    sha256: str


def is_earlier_version(session: Session, row: WatchedFile, stored_file_id: UUID) -> bool:
    """Whether the bytes are another version of this library file, not the one it has now."""
    own_bytes = _record_of(session, row.model_file_id, stored_file_id)

    return own_bytes is None and _is_version(session, row, stored_file_id)


def keeps_its_place(
    session: Session,
    root: Path,
    listing: Listing,
    row: WatchedFile,
    before: Content,
    now: Content,
    copied_to: Collection[str],
) -> bool:
    """Whether the file stays here with these other bytes, which the app knows already.

    May take the library file off the place that the two swapped with.
    """
    if not _is_version(session, row, now.stored_file_id):
        return False

    if _take_back_from_swap(session, row, before, now):
        return False

    return not _is_in_a_new_place(session, root, listing, row, before, copied_to)


def keep_as_earlier_version(session: Session, row: WatchedFile, stored_file_id: UUID) -> None:
    row.state = FileState.DUPLICATE
    # A newer save whose import waits isn't at this path any more.
    release_path(session, row.path, keep_stored_file_id=stored_file_id)


def take_back(session: Session, row: WatchedFile, stored_file_id: UUID) -> bool:
    """A file that was written over holds an earlier version of its own again."""
    displaced = session.scalars(
        select(WatchedFile)
        .where(
            WatchedFile.path == row.path,
            WatchedFile.is_displaced,
            WatchedFile.state != FileState.FORGOTTEN,
        )
        .order_by(WatchedFile.id)
    ).all()
    # Its own library bytes are followed like any moved file, after every file was read.
    old = next((one for one in displaced if is_earlier_version(session, one, stored_file_id)), None)

    if old is None:
        return False

    take_over(session, old, row)
    keep_as_earlier_version(session, row, stored_file_id)

    return True


def _is_version(session: Session, file: WatchedFile, stored_file_id: UUID) -> bool:
    """Whether the library has these bytes as the same part, or the same project, as this file."""
    current = session.scalars(
        select(ImportRecord).where(ImportRecord.model_file_id == file.model_file_id)
    ).all()
    others = session.scalars(
        select(ImportRecord).where(
            ImportRecord.stored_file_id == stored_file_id,
            ImportRecord.model_file_id.is_not(None),
            ImportRecord.status != ImportStatus.CANCELLED,
        )
    ).all()
    revision_ids = [record.revision_id for record in (*current, *others) if record.revision_id]
    revisions = library.revision_refs(session, revision_ids)

    return any(_is_same_lineage(one, other, revisions) for one in current for other in others)


def _is_same_lineage(
    one: ImportRecord, other: ImportRecord, revisions: Mapping[UUID, RevisionRef]
) -> bool:
    one_revision = revisions.get(one.revision_id) if one.revision_id else None
    other_revision = revisions.get(other.revision_id) if other.revision_id else None

    if one_revision and other_revision:
        return one_revision.part_id == other_revision.part_id

    # A project of several parts belongs to the model as a whole, so its name tells it apart.
    return (one.model_id, one.file_name) == (other.model_id, other.file_name)


def _record_of(
    session: Session, model_file_id: UUID | None, stored_file_id: UUID
) -> ImportRecord | None:
    return session.scalar(
        select(ImportRecord)
        .where(
            ImportRecord.model_file_id == model_file_id,
            ImportRecord.stored_file_id == stored_file_id,
        )
        .limit(1)
    )


def _take_back_from_swap(session: Session, row: WatchedFile, before: Content, now: Content) -> bool:
    """Two versions swapped names, and an earlier check saw only one of them.

    That place was kept as an earlier version then. It holds the last bytes of this file, and this
    file now holds its bytes, so both moved.
    """
    holders = session.scalars(
        select(WatchedFile).where(
            WatchedFile.path != row.path,
            ~WatchedFile.is_displaced,
            WatchedFile.state == FileState.DUPLICATE,
            WatchedFile.model_file_id.is_not(None),
            WatchedFile.sha256 == before.sha256,
        )
    ).all()

    for holder in holders:
        if _record_of(session, holder.model_file_id, now.stored_file_id) is not None:
            displace(session, holder, now.sha256)

            return True

    return False


def _is_in_a_new_place(
    session: Session,
    root: Path,
    listing: Listing,
    row: WatchedFile,
    before: Content,
    copied_to: Collection[str],
) -> bool:
    """Whether a new or changed file holds the last bytes of this one.

    A copy that was there already says nothing: the file didn't move to it.
    """
    size = session.scalar(
        select(ImportRecord.size_bytes)
        .where(ImportRecord.stored_file_id == before.stored_file_id)
        .limit(1)
    )
    others = session.scalars(
        select(WatchedFile).where(
            WatchedFile.path != row.path, ~WatchedFile.is_displaced, ~WatchedFile.is_gone
        )
    ).all()

    for other in others:
        was_written = other.replaced_library_file or other.path in copied_to

        if was_written and other.sha256 == before.sha256:
            return True

        is_unread = other.state in _UNREAD_STATES and other.path in listing.files
        # A copy that was only touched held these bytes before too.
        had_them_before = other.sha256 == before.sha256

        if not is_unread or had_them_before or other.size_bytes != size:
            continue

        try:
            other.seen_sha256 = other.seen_sha256 or content_hash(root, other.path)
        except OSError:
            # Nothing is known about it, so it moves nothing.
            continue

        if other.seen_sha256 == before.sha256:
            return True

    return False
