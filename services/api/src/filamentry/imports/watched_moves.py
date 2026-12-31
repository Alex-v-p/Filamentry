"""A file that was moved or renamed in the watched folder.

``docs/design/D3.md``, "Known bytes in a folder never make an import". Filamentry follows a file by
itself only when there is one possible answer. In every other case the owner decides, see
``watched_missing.py``.
"""

from collections.abc import Sequence
from pathlib import Path
from uuid import UUID

from sqlalchemy import ColumnElement, and_, exists, or_, select, update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, ActivityOutcome, LinkedItem
from filamentry.activity.sentences import change
from filamentry.imports import history, history_text, undo_values
from filamentry.imports.contracts import ImportStatus
from filamentry.imports.folder_reading import Listing, content_hash
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.watched_scope import is_in
from filamentry.imports.watched_states import CURRENT_CONTENT, FileState, file_name_of
from filamentry.library import service as library

# The owner let go of such an import, so nothing of it waits for its file.
DROPPED = (ImportStatus.CANCELLED, ImportStatus.DISCARDED)


def follow(
    session: Session,
    root: Path,
    listing: Listing,
    new: WatchedFile,
    *,
    only_displaced: bool = False,
    is_every_file_read: bool = False,
) -> bool:
    """Whether the new file is the only one that is gone, in its new place.

    ``only_displaced``: the place got these bytes in an earlier check, so only a file that was
    written over since can have turned up there.

    ``is_every_file_read``: a place with the last save of a file would be known by now, so the
    earlier bytes of that file can tell where it is.
    """
    old = _only_gone_file(session, new, is_every_file_read)

    if old is None or (only_displaced and not old.is_displaced):
        return False

    # This place holds another version of its own library file. Only a file of the same model takes
    # it over: the version that was here stays in the library and isn't missing.
    is_other_model = old.model_file_id is None or old.model_id != new.model_id

    if new.model_file_id is not None and is_other_model:
        return False

    if _replaced_a_lost_import(session, new):
        return False

    unread = _unread_files(session, new)

    # An answer locks its import and then the watched row. So every import that this can touch is
    # locked before any row is changed.
    lock_waiting_imports(
        session, old.path, new.path, *(file.path for file in unread), displaced_ids=[old.id]
    )

    for row in (old, new, *unread):
        session.refresh(row)

    if _has_unread_copy(root, listing, new, old, unread):
        return False

    old_path = old.path
    take_over(session, old, new)

    # A file that was written over and got its bytes back didn't move.
    if old_path != new.path:
        _record_found(session, new, old_path)

    return True


def _only_gone_file(
    session: Session, new: WatchedFile, is_every_file_read: bool
) -> WatchedFile | None:
    """The gone file with these bytes, unless another file, gone or in place, has them too.

    A file that changed since it was last read counts with its earlier bytes once it is gone: they
    are the last that is known of it. In its place its bytes are read, see ``_has_unread_copy``.
    """
    is_in_place = ~WatchedFile.is_gone
    same_content = session.scalars(
        select(WatchedFile).where(
            is_in(new.folder_id),
            WatchedFile.sha256 == new.sha256,
            WatchedFile.id != new.id,
            or_(
                # A forgotten file isn't looked for, but in its place it is still a copy.
                and_(is_in_place, WatchedFile.state.in_([*CURRENT_CONTENT, FileState.FORGOTTEN])),
                and_(~is_in_place, WatchedFile.state != FileState.FORGOTTEN),
            ),
        )
    ).all()

    if not same_content and is_every_file_read:
        return _only_file_with_these_library_bytes(session, new)

    if len(same_content) != 1:
        return None

    [only] = same_content

    # A copy that never became an import has nothing to follow, and what a file held that was
    # changed before it went is not certain.
    # A file of the library that went back to an earlier version is listed as a duplicate.
    is_import = only.state == FileState.IMPORTED or (
        only.state == FileState.DUPLICATE and only.model_file_id is not None
    )

    return only if only.is_gone and is_import else None


def _only_file_with_these_library_bytes(session: Session, new: WatchedFile) -> WatchedFile | None:
    """A file that was written over while a newer save waited, and has its earlier bytes again.

    Not when that newer save is in the folder too: the file is there then.
    """
    is_its_library_file = exists().where(
        ImportRecord.model_file_id == WatchedFile.model_file_id,
        ImportRecord.stored_file_id == new.stored_file_id,
    )
    same_content = session.scalars(
        select(WatchedFile).where(
            is_in(new.folder_id),
            WatchedFile.is_displaced,
            WatchedFile.state != FileState.FORGOTTEN,
            is_its_library_file,
        )
    ).all()

    if len(same_content) != 1:
        return None

    [only] = same_content

    return None if _is_in_place(session, new.folder_id, only.sha256) else only


def _is_in_place(session: Session, folder_id: UUID | None, sha256: str | None) -> bool:
    """Whether a file in the folder has these bytes."""
    is_there = exists().where(
        is_in(folder_id),
        WatchedFile.sha256 == sha256,
        ~WatchedFile.is_gone,
        WatchedFile.state.in_([*CURRENT_CONTENT, FileState.FORGOTTEN]),
    )

    return bool(session.scalar(select(is_there)))


def _replaced_a_lost_import(session: Session, new: WatchedFile) -> bool:
    """Whether this place held a file whose import still waits, and that is nowhere now.

    Two files that swap names are both still there. But a file that was moved over the only copy of
    one that has no place in the library yet is not followed: the owner says what it is.
    """
    replaced = session.scalars(
        select(WatchedFile.sha256)
        .join(ImportRecord, ImportRecord.displaced_file_id == WatchedFile.id)
        .where(
            is_in(new.folder_id),
            WatchedFile.path == new.path,
            WatchedFile.model_file_id.is_(None),
            WatchedFile.sha256 != new.sha256,
            _is_waiting(),
        )
    ).all()

    return any(not _is_in_place(session, new.folder_id, sha256) for sha256 in replaced)


def _unread_files(session: Session, new: WatchedFile) -> Sequence[WatchedFile]:
    """Files that weren't taken in, or were left out, and could hold the same bytes."""
    return session.scalars(
        select(WatchedFile)
        .where(
            is_in(new.folder_id),
            WatchedFile.id != new.id,
            WatchedFile.size_bytes == new.size_bytes,
            ~WatchedFile.is_gone,
            WatchedFile.state.not_in([*CURRENT_CONTENT, FileState.FORGOTTEN]),
        )
        .order_by(WatchedFile.path)
    ).all()


def _has_unread_copy(
    root: Path,
    listing: Listing,
    new: WatchedFile,
    old: WatchedFile,
    unread: Sequence[WatchedFile],
) -> bool:
    """Whether one of those files has the same bytes."""
    found = False

    for file in unread:
        # An answer that we waited for can have given it its place in the library.
        if file.state in CURRENT_CONTENT:
            continue

        # Nothing in such a share is read, so it may be a copy.
        if listing.is_blocked(file.path):
            found = True
            continue

        try:
            # Kept, so that many moved files of one size are read once each and not once per move.
            file.seen_sha256 = file.seen_sha256 or content_hash(root, file.path)
        except OSError:
            # It may be a copy, and then there is more than one answer.
            found = True
            continue

        if file.seen_sha256 != new.sha256:
            continue

        found = True

        # No later check reads these again, so they are listed as a copy, and as a place, from now.
        # A file of the library stays what it is.
        is_left_out = file.state in (FileState.PROPOSED, FileState.SKIPPED, FileState.LEFT_OUT)

        if is_left_out and file.model_file_id is None:
            file.state = FileState.DUPLICATE
            file.sha256 = new.sha256
            file.model_id = old.model_id
            file.note = f"Same content as “{file_name_of(old)}”"

    return found


def _is_waiting() -> ColumnElement[bool]:
    return and_(ImportRecord.model_file_id.is_(None), ImportRecord.status.not_in(DROPPED))


def waiting_paths(session: Session, folder_id: UUID | None) -> set[str]:
    """Where the files are, or were, of all imports without a place in the library yet."""
    paths = session.scalars(
        select(ImportRecord.watched_path).where(
            _is_waiting(), ImportRecord.folder_id.is_not_distinct_from(folder_id)
        )
    )

    return {path for path in paths if path is not None}


def lock_waiting_imports(
    session: Session, *paths: str, displaced_ids: Sequence[UUID] = ()
) -> Sequence[ImportRecord]:
    """The imports of these paths without a place in the library yet. They find their file by it.

    ``displaced_ids``: files that were written over, which their imports find by ID.
    """
    is_of_these = or_(
        ImportRecord.watched_path.in_(paths), ImportRecord.displaced_file_id.in_(displaced_ids)
    )

    return session.scalars(
        select(ImportRecord)
        .where(is_of_these, _is_waiting())
        .order_by(ImportRecord.id)
        .with_for_update()
    ).all()


def release_path(session: Session, path: str, *, keep_stored_file_id: UUID | None = None) -> None:
    """Another file is at this path now, so a later answer must not claim the path.

    ``keep_stored_file_id``: the content that is there now. An import of just that keeps its path.
    """
    for record in lock_waiting_imports(session, path):
        if record.stored_file_id != keep_stored_file_id:
            record.watched_path = None


def take_over(session: Session, old: WatchedFile, new: WatchedFile) -> None:
    """The new row becomes the file of the old one, which goes away."""
    lock_waiting_imports(session, old.path, new.path, displaced_ids=[old.id])
    release_path(session, new.path)

    # The imports at the path of a displaced file are about what is there now, so it has its own.
    waiting = (
        lock_waiting_imports(session, displaced_ids=[old.id])
        if old.is_displaced
        else lock_waiting_imports(session, old.path)
    )

    for record in waiting:
        record.displaced_file_id = None
        # With its earlier bytes, the newer save that waits isn't in the folder any more.
        record.watched_path = new.path if new.sha256 == old.sha256 else None

    # An answer that was just being saved may have given it its place in the library.
    session.refresh(old)
    _move_placed_imports(session, old, new.path)

    if new.missing_since is not None and new.model_file_id is not None:
        # Nothing looks for the version that was here any more. The library keeps it.
        library.mark_file_missing(session, new.model_file_id, False, record_event=False)
        new.missing_since = None

    new.model_id = old.model_id
    new.model_file_id = old.model_file_id
    new.state = FileState.IMPORTED
    # It brings no model of its own to the group it was accepted in.
    new.group_key = old.group_key
    new.group_name = old.group_name
    new.added_model_id = old.added_model_id
    new.note = None if old.path == new.path else f"Renamed from {old.path}"
    new.replaced_library_file = False

    if old.missing_since is not None and old.model_file_id is not None:
        # A new place has an entry of its own; a return to the old one is told by the library.
        is_back = old.path == new.path
        library.mark_file_missing(session, old.model_file_id, False, record_event=is_back)

    session.delete(old)
    session.flush()


def _move_placed_imports(session: Session, old: WatchedFile, new_path: str) -> None:
    """Reading such an import again writes on the row at its path, so the path has to be true."""
    if old.model_file_id is None:
        return

    # Another file was at the new path before.
    session.execute(
        update(ImportRecord)
        .where(
            ImportRecord.watched_path == new_path,
            ImportRecord.model_file_id != old.model_file_id,
        )
        .values(watched_path=None)
    )
    # Those of a file that was written over lost their path then, see ``watched_known.displace``.
    had_its_place = (
        ImportRecord.displaced_file_id == old.id
        if old.is_displaced
        else ImportRecord.watched_path == old.path
    )
    session.execute(
        update(ImportRecord)
        .where(had_its_place, ImportRecord.model_file_id == old.model_file_id)
        .values(watched_path=new_path, displaced_file_id=None)
    )


def _record_found(session: Session, row: WatchedFile, old_path: str) -> None:
    model, file = library_items(session, row)
    words = history_text.file_found_elsewhere(
        APP, model, file_name_of(row), old_path=old_path, new_path=row.path
    )
    history.log(
        session,
        APP,
        "file.moved",
        words.sentence,
        words.detail,
        target=file,
        target_type="file",
        changes={"path": change(old_path, row.path)},
        items=words.items,
        changed_values=place_values(row),
        outcome=ActivityOutcome.SEEN,
    )


def library_items(
    session: Session, row: WatchedFile
) -> tuple[LinkedItem | None, LinkedItem | None]:
    """The model and the file in the library, for a file that already has them."""
    model = history.model_item(session, row.model_id) if row.model_id else None
    file = LinkedItem("file", row.model_file_id, file_name_of(row)) if row.model_file_id else None

    return model, file


def place_values(row: WatchedFile) -> list[str]:
    return [undo_values.file_place(row.model_file_id)] if row.model_file_id else []
