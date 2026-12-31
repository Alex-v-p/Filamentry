"""A place in the watched folder that holds bytes the app already has.

``docs/design/D3.md``, "Known bytes in a folder never make an import": Filamentry looks at the
bytes, not at the name. A file that was written over keeps a row of its own, without a place
(``WatchedFile.is_displaced``), so that it can be followed, or called missing, like any gone file.
Its imports are tied to that row until then (``ImportRecord.displaced_file_id``).
"""

from collections.abc import Collection
from pathlib import Path
from uuid import UUID

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import unit_of_work
from filamentry.imports.folder_reading import Listing
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.watched_moves import DROPPED, follow, lock_waiting_imports, release_path
from filamentry.imports.watched_scope import is_in
from filamentry.imports.watched_states import FileState, file_name_of
from filamentry.library import service as library
from filamentry.library.contracts import FileRole


def import_of(session: Session, stored_file_id: UUID, model_id: UUID | None) -> ImportRecord | None:
    """An import of these bytes, if the app has them: of the model ``model_id`` when it has one.

    A discarded import is about to lose its bytes, and a file that was taken out of its model is in
    the library no more. Neither makes a file in the folder a known one.
    """
    records = session.scalars(
        select(ImportRecord)
        .where(
            ImportRecord.stored_file_id == stored_file_id,
            ImportRecord.status.not_in(DROPPED),
        )
        .order_by(ImportRecord.id)
    ).all()

    return min(
        (record for record in records if _is_still_there(session, record)),
        key=lambda record: (record.model_id is None, record.model_id != model_id),
        default=None,
    )


def _is_still_there(session: Session, record: ImportRecord) -> bool:
    """Whether the file that the import became is still with its model."""
    is_placed = record.model_id is not None and record.model_file_id is not None

    if record.model_id is None or not is_placed or record.role != FileRole.MODEL:
        return True

    of_model = library.model_files_of(session, [record.model_id])

    return any(stored_file_id == record.stored_file_id for stored_file_id, _ in of_model)


def is_back(session: Session, row: WatchedFile, stored_file_id: UUID) -> bool:
    """Whether the bytes are this file's own: its library file, or its version that still waits."""
    is_library_file = session.scalar(
        select(ImportRecord.id)
        .where(
            ImportRecord.model_file_id == row.model_file_id,
            ImportRecord.stored_file_id == stored_file_id,
        )
        .limit(1)
    )

    if is_library_file is not None:
        release_path(session, row.path, keep_stored_file_id=stored_file_id)

        return True

    # A version that was taken back and saved again finds its waiting import.
    waiting = session.scalar(
        select(ImportRecord)
        .where(
            ImportRecord.stored_file_id == stored_file_id,
            ImportRecord.source == "watched",
            ImportRecord.file_name == file_name_of(row),
            ImportRecord.folder_id.is_not_distinct_from(row.folder_id),
            # One that waits for the owner names no model: its page works out where it belongs.
            or_(ImportRecord.target_model_id == row.model_id, ImportRecord.waits_for_owner),
            ImportRecord.model_file_id.is_(None),
            ImportRecord.status.not_in(DROPPED),
            ImportRecord.watched_path.is_(None),
            # Not the version of another file, which was written over.
            ImportRecord.displaced_file_id.is_(None),
        )
        .order_by(ImportRecord.id)
        .limit(1)
        .with_for_update()
    )

    if waiting is None:
        return False

    waiting.watched_path = row.path

    return True


def displace(
    session: Session,
    row: WatchedFile,
    previous_sha256: str | None,
    previous_stored_file_id: UUID | None,
) -> None:
    """Takes the file off this place, which holds another file's bytes now."""
    gone = WatchedFile(
        folder_id=row.folder_id,
        path=row.path,
        size_bytes=row.size_bytes,
        mtime_ns=row.mtime_ns,
        unchanged_since=row.unchanged_since,
        state=FileState.IMPORTED,
        sha256=previous_sha256,
        stored_file_id=previous_stored_file_id,
        model_id=row.model_id,
        model_file_id=row.model_file_id,
        group_key=row.group_key,
        group_name=row.group_name,
        added_model_id=row.added_model_id,
        missing_since=row.missing_since,
        is_displaced=True,
        is_gone=True,
    )

    # Flushed first, because its imports need its ID.
    session.add(gone)
    session.flush()

    for record in lock_waiting_imports(session, row.path):
        record.watched_path = None
        record.displaced_file_id = gone.id

    # A later read of these imports must not write on the row of this path either.
    if row.model_file_id is not None:
        session.execute(
            update(ImportRecord)
            .where(
                ImportRecord.watched_path == row.path,
                ImportRecord.model_file_id == row.model_file_id,
            )
            .values(watched_path=None, displaced_file_id=gone.id)
        )

    row.model_file_id = None
    row.missing_since = None
    row.group_key = None
    row.group_name = None
    row.added_model_id = None
    row.replaced_library_file = True
    session.flush()


def copies_to_follow(
    factory: sessionmaker[Session], folder_id: UUID | None, copied_to: Collection[str]
) -> list[str]:
    """The places where a gone file may have turned up: new ones, and those of swapped names.

    One with a library file holds another version of it. A gone file with those bytes can have been
    renamed over it, but only in this check: later it is a copy that was already there.
    """
    is_swapped_copy = WatchedFile.replaced_library_file & WatchedFile.model_file_id.is_(None)

    with unit_of_work(factory) as session:
        return list(
            session.scalars(
                select(WatchedFile.path)
                .where(
                    is_in(folder_id),
                    WatchedFile.state == FileState.DUPLICATE,
                    ~WatchedFile.is_gone,
                    WatchedFile.path.in_(copied_to) | is_swapped_copy,
                )
                .order_by(WatchedFile.path)
            )
        )


def follow_copy(
    session: Session, root: Path, listing: Listing, path: str, is_new_copy: bool
) -> bool:
    """Whether the copy is a gone file in its new place."""
    # A path with an import of its own isn't a new place.
    if lock_waiting_imports(session, path):
        return False

    row = session.scalar(
        select(WatchedFile).where(
            is_in(listing.folder_id),
            WatchedFile.path == path,
            ~WatchedFile.is_displaced,
            WatchedFile.state == FileState.DUPLICATE,
        )
    )

    if row is None:
        return False

    return follow(
        session, root, listing, row, only_displaced=not is_new_copy, is_every_file_read=True
    )
