"""Missing files that Filamentry doesn't follow by itself: the owner says what became of them.

``docs/design/D3.md``, "Missing".
"""

from collections.abc import Sequence
from pathlib import PurePosixPath
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.imports import history, history_text
from filamentry.imports.folders import left_out
from filamentry.imports.folders.models import Folder
from filamentry.imports.folders.schemas import LeftOutReason
from filamentry.imports.models import ImportRecord, WatchedFile
from filamentry.imports.watched_disk import FolderState
from filamentry.imports.watched_moves import (
    library_items,
    lock_waiting_imports,
    place_values,
    take_over,
)
from filamentry.imports.watched_scope import AnyFolder, id_of, is_in, lock
from filamentry.imports.watched_states import FileState, file_name_of
from filamentry.imports.watched_subfolders import lost_subfolders
from filamentry.library import service as library


def missing_files(
    session: Session, folder_id: UUID | None = None, *, limit: int, offset: int
) -> tuple[Sequence[WatchedFile], int]:
    """One page, newest first, and how many there are."""
    is_missing = and_(is_in(folder_id), WatchedFile.missing_since.is_not(None))
    total = session.scalar(select(func.count()).select_from(WatchedFile).where(is_missing))
    rows = session.scalars(
        select(WatchedFile)
        .where(is_missing)
        .order_by(WatchedFile.missing_since.desc(), WatchedFile.path)
        .limit(limit)
        .offset(offset)
    ).all()

    return rows, total or 0


def new_places(
    session: Session, missing: Sequence[WatchedFile], folder_id: UUID | None = None
) -> dict[UUID, list[WatchedFile]]:
    """Per missing file every place with the same bytes that no other file of the library needs.

    A place that is listed as a copy can have a library file of its own, and hold another version of
    it. That file isn't missing when the place gets this one: the library keeps it.
    """
    library_copies = _library_copies(session, missing)
    places = session.scalars(
        select(WatchedFile)
        .where(
            is_in(folder_id),
            or_(
                WatchedFile.sha256.in_([file.sha256 for file in missing if file.sha256]),
                WatchedFile.stored_file_id.in_(set[UUID]().union(*library_copies.values())),
            ),
            WatchedFile.state.in_([FileState.DUPLICATE, FileState.FORGOTTEN]),
            ~WatchedFile.is_gone,
        )
        .order_by(WatchedFile.path)
    ).all()

    # Nothing in a share that waits is offered: it may hold something else by now.
    waiting = tuple(lost_subfolders(session, folder_id))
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
    """What the library has of each file.

    That can differ from its last bytes: those may be a newer save whose import still waits, or an
    earlier version that was put back.
    """
    missing_ids = {file.model_file_id: file.id for file in missing if file.model_file_id}
    copies: dict[UUID, set[UUID]] = {file.id: set() for file in missing}

    for record in session.scalars(
        select(ImportRecord).where(ImportRecord.model_file_id.in_(missing_ids))
    ):
        if record.model_file_id is not None:
            copies[missing_ids[record.model_file_id]].add(record.stored_file_id)

    return copies


def use_place(
    session: Session, actor: Actor, missing_id: UUID, place_id: UUID, folder_id: UUID | None = None
) -> None:
    """The owner says where the missing file is now: a place with the same content."""
    old = _to_place(session, lock(session, folder_id), missing_id)
    places = new_places(session, [old], folder_id)[old.id]
    place = next((one for one in places if one.id == place_id), None)

    if place is None:
        raise _taken()

    _set_place(session, actor, old, place)


def use_path(session: Session, actor: Actor, missing_id: UUID, path: str, folder: Folder) -> None:
    """The same by its place, also for a file that was saved again after it was moved. That newer
    content stays an import that asks what it is."""
    old = _to_place(session, folder, missing_id)
    place = next((one for one in places_of_kind(session, folder, old) if one.path == path), None)

    if place is None:
        raise _taken()

    _set_place(session, actor, old, place)


def places_of_kind(session: Session, folder: Folder, missing: WatchedFile) -> list[WatchedFile]:
    """ "Find it": files of the same kind that no other file of the library needs. Those with the
    same content come first."""
    same = new_places(session, [missing], folder.id)[missing.id]
    known = {one.id for one in same}
    ending = PurePosixPath(missing.path).suffix.lower()
    others = session.scalars(
        select(WatchedFile)
        .where(
            is_in(folder.id),
            func.lower(WatchedFile.path).endswith(ending, autoescape=True),
            WatchedFile.model_file_id.is_(None),
            WatchedFile.sha256.is_not(None),
            ~WatchedFile.is_gone,
            ~WatchedFile.is_displaced,
        )
        .order_by(WatchedFile.path)
    )
    waiting = tuple(lost_subfolders(session, folder.id))

    return [
        *same,
        *(one for one in others if one.id not in known and not one.path.startswith(waiting)),
    ]


def _to_place(session: Session, folder: AnyFolder, missing_id: UUID) -> WatchedFile:
    # The places are those of the last good check. On another disk there may be other files.
    if folder.state != FolderState.AVAILABLE:
        raise ConflictError("The folder can't be checked now, so the file stays where it was.")

    return missing_file(session, missing_id, id_of(folder))


def _taken() -> ConflictError:
    return ConflictError("That place is used already, or holds another file now.")


def _set_place(session: Session, actor: Actor, old: WatchedFile, place: WatchedFile) -> None:
    old_path = old.path
    has_newer_content = place.sha256 != old.sha256
    newer = [
        record
        for record in lock_waiting_imports(session, place.path, displaced_ids=[old.id])
        if has_newer_content and record.stored_file_id == place.stored_file_id
    ]
    take_over(session, old, place)

    for record in newer:
        record.watched_path = place.path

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


def forget(session: Session, actor: Actor, missing_id: UUID, folder_id: UUID | None = None) -> None:
    """Stops looking for the file. Its model and the copy in the library stay.

    Also possible while the folder is out of reach: it says nothing about what is in the folder.
    """
    lock(session, folder_id)
    row = missing_file(session, missing_id, folder_id)
    row.state = FileState.FORGOTTEN
    row.missing_since = None

    if row.model_file_id is not None:
        # Nothing looks for it any more, so nothing would ever take this mark away.
        library.mark_file_missing(session, row.model_file_id, False, record_event=False)

    if folder_id is not None and row.sha256 is not None:
        left_out.remember(session, folder_id, row, row.sha256, LeftOutReason.FORGOTTEN)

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


def missing_file(session: Session, missing_id: UUID, folder_id: UUID | None) -> WatchedFile:
    row = session.get(WatchedFile, missing_id)

    # A file that was followed or got its new place lives on in the row of that place.
    if row is None or row.folder_id != folder_id:
        raise NotFoundError("This file isn't missing any more.")

    if row.missing_since is None:
        raise ConflictError("This file isn't missing any more.")

    return row
