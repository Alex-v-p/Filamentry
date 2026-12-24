"""Missing files that Filamentry doesn't follow by itself: the owner says what became of them.

``docs/design/D3.md``, "Missing".
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.imports import history, history_text
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.watched import lock_folder
from filamentry.imports.watched_disk import FolderState
from filamentry.imports.watched_moves import library_items, place_values, take_over
from filamentry.imports.watched_states import FileState, file_name_of
from filamentry.imports.watched_subfolders import lost_subfolders
from filamentry.library import service as library


def missing_files(
    session: Session, *, limit: int, offset: int
) -> tuple[Sequence[WatchedFile], int]:
    """One page, newest first, and how many there are."""
    is_missing = WatchedFile.missing_since.is_not(None)
    total = session.scalar(select(func.count()).select_from(WatchedFile).where(is_missing))
    rows = session.scalars(
        select(WatchedFile)
        .where(is_missing)
        .order_by(WatchedFile.missing_since.desc(), WatchedFile.path)
        .limit(limit)
        .offset(offset)
    ).all()

    return rows, total or 0


def new_places(session: Session, missing: Sequence[WatchedFile]) -> dict[UUID, list[WatchedFile]]:
    """Per missing file every place with the same bytes that no other file of the library uses."""
    library_copies = _library_copies(session, missing)
    places = session.scalars(
        select(WatchedFile)
        .where(
            or_(
                WatchedFile.sha256.in_([file.sha256 for file in missing if file.sha256]),
                WatchedFile.stored_file_id.in_(set[UUID]().union(*library_copies.values())),
            ),
            WatchedFile.state.in_([FileState.DUPLICATE, FileState.FORGOTTEN]),
            ~WatchedFile.is_gone,
            # Not the place of another file of the library, except one that nobody looks for.
            or_(WatchedFile.model_file_id.is_(None), WatchedFile.state == FileState.FORGOTTEN),
        )
        .order_by(WatchedFile.path)
    ).all()

    # Nothing in a share that waits is offered: it may hold something else by now.
    waiting = tuple(lost_subfolders(session))
    places = [place for place in places if not place.path.startswith(waiting)]

    return {
        file.id: [
            place
            for place in places
            if place.sha256 == file.sha256 or place.stored_file_id in library_copies[file.id]
        ]
        for file in missing
    }


def _library_copies(session: Session, missing: Sequence[WatchedFile]) -> dict[UUID, set[UUID]]:
    """What the library has of each file that was written over.

    That can differ from its last bytes: those may be a newer save whose import still waits.
    """
    written_over = {file.model_file_id: file.id for file in missing if file.is_displaced}
    copies: dict[UUID, set[UUID]] = {file.id: set() for file in missing}

    for model_file_id, stored_file_id in session.execute(
        select(ImportRecord.model_file_id, ImportRecord.stored_file_id).where(
            ImportRecord.model_file_id.in_(written_over)
        )
    ):
        copies[written_over[model_file_id]].add(stored_file_id)

    return copies


def use_place(session: Session, actor: Actor, missing_id: UUID, place_id: UUID) -> None:
    """The owner says where the missing file is now."""
    folder = lock_folder(session)

    # The places are those of the last good check. On another disk there may be other files.
    if folder.state != FolderState.AVAILABLE:
        raise ConflictError("The folder can't be checked now, so the file stays where it was.")

    old = _missing_file(session, missing_id)
    place = next((one for one in new_places(session, [old])[old.id] if one.id == place_id), None)

    if place is None:
        raise ConflictError("That place is used already, or holds another file now.")

    old_path = old.path
    take_over(session, old, place)

    model, file = library_items(session, place)
    words = history_text.file_place_set(
        actor, model, file_name_of(place), old_path=old_path, new_path=place.path
    )
    history.log(
        session,
        actor,
        "file.place_set",
        words.sentence,
        words.detail,
        target=file,
        target_type="file",
        changes={"path": change(old_path, place.path)},
        items=words.items,
        changed_values=place_values(place),
        can_undo=True,
    )


def forget(session: Session, actor: Actor, missing_id: UUID) -> None:
    """Stops looking for the file. Its model and the copy in the library stay.

    Also possible while the folder is out of reach: it says nothing about what is in the folder.
    """
    lock_folder(session)
    row = _missing_file(session, missing_id)
    row.state = FileState.FORGOTTEN
    row.missing_since = None

    if row.model_file_id is not None:
        # Nothing looks for it any more, so nothing would ever take this mark away.
        library.mark_file_missing(session, row.model_file_id, False, record_event=False)

    model, file = library_items(session, row)
    words = history_text.file_forgotten(actor, model, file_name_of(row))
    history.log(
        session,
        actor,
        "file.forgotten",
        words.sentence,
        words.detail,
        target=file,
        target_type="file",
        facts={"path": row.path},
        items=words.items,
        changed_values=place_values(row),
        can_undo=True,
    )


def _missing_file(session: Session, missing_id: UUID) -> WatchedFile:
    row = session.get(WatchedFile, missing_id)

    # A file that was followed or got its new place lives on in the row of that place.
    if row is None:
        raise NotFoundError("This file isn't missing any more.")

    if row.missing_since is None:
        raise ConflictError("This file isn't missing any more.")

    return row
