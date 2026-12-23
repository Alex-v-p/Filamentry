"""A file that was moved or renamed in the watched folder.

``docs/design/D3.md``, "Known bytes in a folder never make an import". Filamentry follows a file by
itself only when there is one possible answer. In every other case the owner decides, see
``watched_missing.py``.
"""

from pathlib import Path

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP, ActivityOutcome, LinkedItem
from filamentry.activity.sentences import change
from filamentry.imports import history, history_text, undo_values
from filamentry.imports.folder_reading import content_hash
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.watched_states import CURRENT_CONTENT, FileState, file_name_of
from filamentry.library import service as library


def follow(session: Session, root: Path, new: WatchedFile) -> bool:
    """Whether the new file is the only one that is gone, in its new place."""
    old = _only_gone_file(session, new)

    if old is None or _has_unread_copy(session, root, new, old):
        return False

    old_path = old.path
    take_over(session, old, new)
    _record_found(session, new, old_path)

    return True


def _only_gone_file(session: Session, new: WatchedFile) -> WatchedFile | None:
    """The gone file with these bytes, unless another file, gone or in place, has them too."""
    same_content = session.scalars(
        select(WatchedFile).where(
            WatchedFile.sha256 == new.sha256,
            WatchedFile.id != new.id,
            or_(
                WatchedFile.state.in_(CURRENT_CONTENT),
                # A forgotten file isn't looked for, but in its place it is still a copy.
                and_(WatchedFile.state == FileState.FORGOTTEN, WatchedFile.absent_scans == 0),
            ),
        )
    ).all()

    if len(same_content) != 1:
        return None

    [only] = same_content

    # A copy that never became an import has nothing to follow.
    is_import = only.state == FileState.IMPORTED

    return only if only.absent_scans > 0 and is_import else None


def _has_unread_copy(session: Session, root: Path, new: WatchedFile, old: WatchedFile) -> bool:
    """Whether a file that wasn't taken in yet, or was left out, has the same bytes."""
    unread = session.scalars(
        select(WatchedFile)
        .where(
            WatchedFile.id != new.id,
            WatchedFile.size_bytes == new.size_bytes,
            WatchedFile.absent_scans == 0,
            WatchedFile.state.not_in([*CURRENT_CONTENT, FileState.FORGOTTEN]),
        )
        .order_by(WatchedFile.path)
    )
    found = False

    for file in unread:
        try:
            is_copy = content_hash(root, file.path) == new.sha256
        except OSError:
            # It may be a copy, and then there is more than one answer.
            found = True
            continue

        if not is_copy:
            continue

        found = True

        # No later check reads these again, so they are listed as a copy, and as a place, from now.
        if file.state in (FileState.PROPOSED, FileState.SKIPPED):
            file.state = FileState.DUPLICATE
            file.sha256 = new.sha256
            file.model_id = old.model_id
            file.note = f"Same content as “{file_name_of(old)}”"

    return found


def take_over(session: Session, old: WatchedFile, new: WatchedFile) -> None:
    """The new row becomes the file of the old one, which goes away."""
    # Imports that still wait for an answer find their file by its path.
    waiting = session.scalars(
        select(ImportRecord)
        .where(ImportRecord.watched_path == old.path, ImportRecord.model_file_id.is_(None))
        .with_for_update()
    )

    for record in waiting:
        record.watched_path = new.path

    # An answer that was just being saved may have given it its place in the library.
    session.refresh(old)

    new.model_id = old.model_id
    new.model_file_id = old.model_file_id
    new.state = FileState.IMPORTED
    # It brings no model of its own to the group it was accepted in.
    new.group_key = old.group_key
    new.group_name = old.group_name
    new.added_model_id = old.added_model_id
    new.note = f"Renamed from {old.path}"

    if old.missing_since is not None and old.model_file_id is not None:
        # Its new place is the one entry about this.
        library.mark_file_missing(session, old.model_file_id, False, record_event=False)

    session.delete(old)
    session.flush()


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
