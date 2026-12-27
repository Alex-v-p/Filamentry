"""A watched file that goes back to an earlier version of itself.

``docs/design/D3.md``, "Known bytes in a folder never make an import": its place still holds a
version of the same part, so the file stays the library file it is and nothing is missing. It is
only listed under "Already in your library". When its last bytes turned up in another place, the
file moved there, and it is followed like any other.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import ColumnElement, Exists, and_, exists, select
from sqlalchemy.orm import Session, aliased

from filamentry.imports.folder_reading import Listing, content_hash
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.watched_known import displace
from filamentry.imports.watched_moves import (
    DROPPED,
    follow,
    lock_waiting_imports,
    release_path,
    take_over,
)
from filamentry.imports.watched_scope import is_in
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
    """Whether the file stays here with these other bytes, which the app knows already."""
    return _is_version(session, row, now.stored_file_id) and not _is_in_a_new_place(
        session, root, listing, row.path, before, copied_to
    )


def keep_as_earlier_version(session: Session, row: WatchedFile, stored_file_id: UUID) -> None:
    row.state = FileState.DUPLICATE
    # A newer save whose import waits isn't at this path any more.
    release_path(session, row.path, keep_stored_file_id=stored_file_id)


def take_back(
    session: Session,
    root: Path,
    listing: Listing,
    row: WatchedFile,
    stored_file_id: UUID,
    copied_to: Collection[str],
) -> bool:
    """A file that was written over holds an earlier version of its own again."""
    displaced = session.scalars(
        select(WatchedFile)
        .where(
            is_in(row.folder_id),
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

    if old.stored_file_id is not None and old.sha256 is not None:
        last = Content(old.stored_file_id, old.sha256)

        # It moved, and is followed to that place instead.
        if _is_in_a_new_place(session, root, listing, row.path, last, copied_to):
            return False

    take_over(session, old, row)
    keep_as_earlier_version(session, row, stored_file_id)

    return True


def follow_swapped_versions(session: Session, root: Path, listing: Listing) -> int:
    """Follows versions that swapped names while a check could see only one of them.

    Both places were kept as another version then, but each holds the library bytes of the other.
    Returns how many files were followed.
    """
    followed = 0

    for one, other in _swapped_pairs(session, listing.folder_id):
        if listing.is_blocked(one.path) or listing.is_blocked(other.path):
            continue

        # An answer locks its import before the watched row, so these are locked in that order too.
        lock_waiting_imports(session, one.path, other.path)
        session.refresh(one)
        session.refresh(other)

        if not _hold_each_other(session, one, other):
            continue

        # With a third copy there is more than one answer, and then both stay where they are.
        with session.begin_nested() as attempt:
            bytes_of_one = (other.sha256, other.stored_file_id)
            bytes_of_other = (one.sha256, one.stored_file_id)
            displace(session, one, *bytes_of_one)
            displace(session, other, *bytes_of_other)

            if all(
                follow(session, root, listing, place, is_every_file_read=True)
                for place in (one, other)
            ):
                followed += 2
            else:
                attempt.rollback()

    return followed


def _swapped_pairs(
    session: Session, folder_id: UUID | None
) -> Sequence[tuple[WatchedFile, WatchedFile]]:
    one = aliased(WatchedFile)
    other = aliased(WatchedFile)

    def is_kept_as_other_version(file: type[WatchedFile]) -> ColumnElement[bool]:
        return and_(~file.is_displaced, ~file.is_gone, file.state == FileState.DUPLICATE)

    def has_library_bytes_of(place: type[WatchedFile], file: type[WatchedFile]) -> Exists:
        return exists().where(
            ImportRecord.model_file_id == file.model_file_id,
            ImportRecord.stored_file_id == place.stored_file_id,
        )

    pairs = session.execute(
        select(one, other)
        .where(
            one.folder_id.is_not_distinct_from(folder_id),
            other.folder_id.is_not_distinct_from(folder_id),
            one.path < other.path,
            is_kept_as_other_version(one),
            is_kept_as_other_version(other),
            has_library_bytes_of(one, other),
            has_library_bytes_of(other, one),
        )
        .order_by(one.path, other.path)
    )

    return [(first, second) for first, second in pairs]


def _hold_each_other(session: Session, one: WatchedFile, other: WatchedFile) -> bool:
    """Whether each of the two still holds the library bytes of the other."""
    return all(
        file.state == FileState.DUPLICATE
        and file.model_file_id is not None
        and place.stored_file_id is not None
        and _record_of(session, file.model_file_id, place.stored_file_id) is not None
        for file, place in ((one, other), (other, one))
    )


def _is_version(session: Session, file: WatchedFile, stored_file_id: UUID) -> bool:
    """Whether the library has these bytes as the same part, or the same project, as this file."""
    current = session.scalars(
        select(ImportRecord).where(ImportRecord.model_file_id == file.model_file_id)
    ).all()
    others = session.scalars(
        select(ImportRecord).where(
            ImportRecord.stored_file_id == stored_file_id,
            ImportRecord.model_file_id.is_not(None),
            ImportRecord.status.not_in(DROPPED),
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

    # A file of several parts belongs to the model as a whole, and a new version of it to the same
    # project. The name says nothing: it can change, and two projects can have the same one.
    if one.project_id or other.project_id:
        return one.project_id == other.project_id

    has_no_revision = one.revision_id is None and other.revision_id is None

    return has_no_revision and (one.model_id, one.file_name) == (other.model_id, other.file_name)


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


def _is_in_a_new_place(
    session: Session,
    root: Path,
    listing: Listing,
    path: str,
    before: Content,
    copied_to: Collection[str],
) -> bool:
    """Whether a new or changed file holds the last bytes of the file at this path.

    A copy that was there already says nothing: the file didn't move to it. Nor does one in a share
    that waits, which may hold something else by now.
    """
    in_place = session.scalars(
        select(WatchedFile)
        .where(
            is_in(listing.folder_id),
            WatchedFile.path != path,
            ~WatchedFile.is_displaced,
            ~WatchedFile.is_gone,
        )
        .order_by(WatchedFile.path)
    ).all()
    others = [other for other in in_place if not listing.is_blocked(other.path)]

    if any(
        other.sha256 == before.sha256 and (other.replaced_library_file or other.path in copied_to)
        for other in others
    ):
        return True

    size = session.scalar(
        select(ImportRecord.size_bytes)
        .where(ImportRecord.stored_file_id == before.stored_file_id)
        .limit(1)
    )
    unread = [
        other
        for other in others
        if other.state in _UNREAD_STATES
        and other.path in listing.files
        and other.size_bytes == size
        # A copy that was only touched held these bytes before too.
        and other.sha256 != before.sha256
    ]

    # An answer locks its import before the watched row, so these are locked in that order too.
    lock_waiting_imports(session, *(other.path for other in unread))

    for other in unread:
        session.refresh(other)

        try:
            other.seen_sha256 = other.seen_sha256 or content_hash(root, other.path)
        except OSError:
            # Nothing is known about it, so it moves nothing.
            continue

        if other.seen_sha256 == before.sha256:
            return True

    return False
