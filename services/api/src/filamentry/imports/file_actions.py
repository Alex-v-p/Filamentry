"""What the menu of a file does on the page of a model: move, rename and remove (D2, "Files,
uploads and links"), and the Undo of everything that happened to figures.

The library has the file and this module has what the file said about plates. Each act changes both
in one transaction, with one entry in the history.
"""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter, Actor, LinkedItem, UndoAvailability
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.imports import (
    figure_answers,
    figure_history,
    figure_moves,
    figure_store,
    history,
    history_text,
    locks,
    shapes,
    undo_values,
)
from filamentry.imports.estimate_state import estimate_states
from filamentry.imports.figure_catch_up import catch_up
from filamentry.imports.figure_files import plates_that_know, record_of
from filamentry.imports.figures.events import FileGone
from filamentry.imports.figures.which_project import Gone
from filamentry.imports.models import Plate, WatchedFile
from filamentry.imports.schemas_model_page import FileActionOut, PlateStateNow
from filamentry.imports.watched_states import FileState
from filamentry.library import service as library
from filamentry.library.contracts import RevisionRef
from filamentry.library.schemas_page import LibraryFileRow

_FORGOTTEN = "file.forgotten"
_MOVED = "file.moved_to_revision"

# In the facts of the entry about a forgotten file, for putting it back.
_FORGOTTEN_FILE = "forgotten_file"


def _find_file(session: Session, model_id: UUID, model_file_id: UUID) -> LibraryFileRow:
    rows = library.files_of_page(session, model_id)
    row = next((one for one in rows if one.id == model_file_id), None)

    if row is None:
        raise NotFoundError("This file isn't with this model any more.")

    return row


# --- Moving ---------------------------------------------------------------------------------------


def move_to_revision(
    session: Session, actor: Actor, model_id: UUID, model_file_id: UUID, revision_id: UUID
) -> FileActionOut:
    """Another shape isn't asked about: the figures are old there, and the revision keeps its own.

    A tick doesn't move along. A repeat changes nothing.
    """
    locks.lock_model(session, model_id)
    row = _find_file(session, model_id, model_file_id)
    target = _revision_of(session, model_id, revision_id)

    if row.revision_id == target.revision_id:
        return FileActionOut(model_file_id=model_file_id)

    if row.revision_id is None:
        # ASSUMPTION(whole-model-file): figures of a file of the whole model joined no plate, and
        # the figures rule has no event for a file that comes from there. Adding it again does it.
        raise ConflictError(
            "This file belongs to the whole model. Add it to the revision instead.",
            code="belongs_to_whole_model",
        )

    known = plates_that_know(session, model_file_id)
    has_figures = record_of(session, model_file_id) is not None
    joined = figure_moves.file_moved(session, actor, model_file_id, row.revision_id, revision_id)

    if not has_figures:
        # Nothing was read from it, so the figures rule has no entry about the move either.
        move = figure_moves.FileMove(model_file_id, (), (), row.revision_id, revision_id)
        figure_history.record_file_moved(
            session,
            actor,
            model_file_id,
            (row.revision_id, revision_id),
            figure_store.new_task(),
            [],
            move.as_facts(),
        )

    library.move_file_to_revision(session, actor, model_file_id, revision_id)
    session.flush()

    return FileActionOut(
        model_file_id=model_file_id,
        event_id=_newest_entry(session, _MOVED, model_file_id),
        asks_plate=has_figures and not joined and _gives_figures(session, model_file_id),
        plates=_states_now(session, [*known, *joined]),
    )


def _revision_of(session: Session, model_id: UUID, revision_id: UUID) -> RevisionRef:
    ref = library.revision_refs(session, [revision_id]).get(revision_id)

    if ref is None or ref.is_deleted or ref.model_id != model_id:
        raise NotFoundError("This revision does not exist.")

    return ref


def _gives_figures(session: Session, model_file_id: UUID) -> bool:
    record = record_of(session, model_file_id)
    plates = (record.found or {}).get("plates", []) if record else []

    return any(
        plate.get("total_grams") or plate.get("duration_s") or plate.get("channels")
        for plate in plates
    )


def _newest_entry(session: Session, action: str, model_file_id: UUID) -> UUID | None:
    """The one that was written in this transaction: the model is locked, so nobody else wrote one
    about this file in between."""
    entries, _ = activity.list_events(
        session, ActivityFilter(actions=(action,), item_ids=(model_file_id,)), limit=1
    )

    if not entries or entries[0].undo.availability is not UndoAvailability.POSSIBLE:
        return None

    return entries[0].id


def _states_now(session: Session, plate_ids: Sequence[UUID]) -> list[PlateStateNow]:
    states = estimate_states(session, sorted(set(plate_ids)))
    rows = session.scalars(
        select(Plate)
        .where(Plate.id.in_(states), Plate.archived_at.is_(None))
        .order_by(Plate.position, Plate.id)
    )

    return [PlateStateNow(plate_id=row.id, name=row.name, state=states[row.id]) for row in rows]


# --- Renaming -------------------------------------------------------------------------------------


def rename(
    session: Session, actor: Actor, model_id: UUID, model_file_id: UUID, name: str
) -> FileActionOut:
    """Only the name here and of the download. Figures never change by it."""
    _find_file(session, model_id, model_file_id)
    event_id = library.rename_file(session, actor, model_file_id, name)

    # Its Undo is that of the library: ``POST /library/undo/{event_id}``.
    return FileActionOut(model_file_id=model_file_id, event_id=event_id)


# --- Removing -------------------------------------------------------------------------------------


def remove(session: Session, actor: Actor, model_id: UUID, model_file_id: UUID) -> FileActionOut:
    """An uploaded file goes for good. One from a watched folder is only forgotten, with Undo.

    The figures that came from it stay with their plates, in the state that they had.
    """
    locks.lock_model(session, model_id)
    row = _find_file(session, model_id, model_file_id)
    known = plates_that_know(session, model_file_id)

    if row.watched_path is not None:
        event_id = _forget(session, actor, model_id, row)
    else:
        event_id = None

        if record_of(session, model_file_id) is None:
            figure_history.record_file_deleted(session, actor, model_id, model_file_id)

        figure_moves.file_deleted(session, actor, model_file_id)

    library.remove_file(session, model_file_id)
    session.flush()

    return FileActionOut(
        model_file_id=model_file_id, event_id=event_id, plates=_states_now(session, known)
    )


def _forget(session: Session, actor: Actor, model_id: UUID, row: LibraryFileRow) -> UUID | None:
    plate_ids = sorted(plates_that_know(session, row.id))
    catch_up(session, plate_ids)
    left = shapes.mark_gone(session, row.id)
    task = figure_store.new_task()

    for plate_id in plate_ids:
        event = FileGone(str(row.id), Gone.DELETED)
        figure_store.append(session, actor, plate_id, [event], task)

    # While it is forgotten the folder check leaves it alone, so it isn't offered again.
    watched = session.scalars(select(WatchedFile).where(WatchedFile.model_file_id == row.id)).all()
    states = {str(one.id): one.state for one in watched}

    for one in watched:
        one.state = FileState.FORGOTTEN

    words = history_text.file_forgotten(actor, history.model_item(session, model_id), row.name)
    history.log(
        session,
        actor,
        _FORGOTTEN,
        words.sentence,
        words.detail,
        target=LinkedItem("file", row.id, row.name),
        items=words.items,
        facts={
            "path": row.watched_path,
            # What ``figure_history.undoable`` reads.
            figure_history.TASK: str(task),
            "plate_ids": [str(one) for one in plate_ids],
            _FORGOTTEN_FILE: {
                "file_id": str(row.id),
                "revisions": [str(one) for one in left],
                "watched": states,
            },
        },
        changed_values=[undo_values.file_revision(row.id), undo_values.file_place(row.id)],
        can_undo=True,
    )

    return _newest_entry(session, _FORGOTTEN, row.id)


# --- Undo -----------------------------------------------------------------------------------------


def undo(session: Session, actor: Actor, event_id: UUID) -> UUID:
    """Takes one act on figures back, with what the library did for it. Undoing the undo does it
    again. Returns the entry about it."""
    act = figure_history.undoable(session, event_id)
    forgotten: dict[str, Any] | None = activity.get_event(session, event_id).facts.get(
        _FORGOTTEN_FILE
    )
    file_id = (act.file or forgotten or {}).get("file_id")

    if file_id is not None:
        _lock_model_of(session, UUID(file_id))

    undone_id = figure_answers.undo_event(session, actor, event_id)

    if act.file is not None:
        move = figure_moves.FileMove.from_facts(act.file)
        back_to = move.to_id if act.is_put_back else move.from_id
        library.move_file_to_revision(session, actor, move.file_id, back_to)

    if forgotten is not None:
        _put_back_or_forget_again(session, forgotten, is_forgotten=act.is_put_back)

    session.flush()

    return undone_id


def _lock_model_of(session: Session, model_file_id: UUID) -> None:
    record = record_of(session, model_file_id)

    if record is not None and record.model_id is not None:
        locks.lock_model(session, record.model_id)


def _put_back_or_forget_again(
    session: Session, forgotten: Mapping[str, Any], *, is_forgotten: bool
) -> None:
    file_id = UUID(forgotten["file_id"])
    revisions = [UUID(one) for one in forgotten["revisions"]]
    states: Mapping[str, str] = forgotten["watched"]

    if is_forgotten:
        library.remove_file(session, file_id)
    else:
        library.restore_file(session, file_id)

    shapes.set_gone(session, file_id, revisions, is_gone=is_forgotten)

    for watched_id, state in states.items():
        row = session.get(WatchedFile, UUID(watched_id))

        # Its place can hold another file since, which is a file of its own now.
        if row is not None and row.model_file_id == file_id:
            row.state = FileState.FORGOTTEN if is_forgotten else state
