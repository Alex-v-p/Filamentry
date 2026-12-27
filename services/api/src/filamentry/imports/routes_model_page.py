"""Routes for the plates and the files on the page of a model (D2)."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.imports import file_actions
from filamentry.imports.revision_plates import model_plate_figures_out, revision_plates_out
from filamentry.imports.schemas_model_page import (
    FigureEventUndone,
    FileActionOut,
    FileNameIn,
    FileRevisionIn,
    ModelPlateFiguresOut,
    RevisionPlatesOut,
)

router = APIRouter()


@router.get("/revisions/{revision_id}/plates")
def list_revision_plates(session: SessionDep, revision_id: UUID) -> RevisionPlatesOut:
    """The plates of one revision with every set of figures, and what they need together."""
    return revision_plates_out(session, revision_id)


@router.get("/models/{model_id}/plate-figures")
def list_model_plate_figures(session: SessionDep, model_id: UUID) -> ModelPlateFiguresOut:
    """Every plate with every set of figures. What they hold is changed in ``catalogue``."""
    return model_plate_figures_out(session, model_id)


@router.put("/models/{model_id}/files/{model_file_id}/revision")
def put_file_under_revision(
    session: SessionDep,
    key: IdempotencyKey,
    model_id: UUID,
    model_file_id: UUID,
    change: FileRevisionIn,
) -> FileActionOut:
    return run_once(
        session,
        scope=f"imports.file_revision:{model_file_id}",
        key=key,
        request=change,
        result_type=FileActionOut,
        operation=lambda: file_actions.move_to_revision(
            session, OWNER, model_id, model_file_id, change.revision_id
        ),
    )


@router.put("/models/{model_id}/files/{model_file_id}/name")
def rename_file(
    session: SessionDep,
    key: IdempotencyKey,
    model_id: UUID,
    model_file_id: UUID,
    change: FileNameIn,
) -> FileActionOut:
    """Refused for a file from a watched folder. Its Undo is ``POST /library/undo/{event_id}``."""
    return run_once(
        session,
        scope=f"imports.file_name:{model_file_id}",
        key=key,
        request=change,
        result_type=FileActionOut,
        operation=lambda: file_actions.rename(session, OWNER, model_id, model_file_id, change.name),
    )


@router.delete("/models/{model_id}/files/{model_file_id}")
def remove_file(
    session: SessionDep, key: IdempotencyKey, model_id: UUID, model_file_id: UUID
) -> FileActionOut:
    """For good, or only forgotten when it is from a watched folder: then ``event_id`` is there."""
    return run_once(
        session,
        scope=f"imports.remove_file:{model_file_id}",
        key=key,
        request={},
        result_type=FileActionOut,
        operation=lambda: file_actions.remove(session, OWNER, model_id, model_file_id),
    )


@router.post("/figure-events/{event_id}/undo")
def undo_figure_event(
    session: SessionDep, key: IdempotencyKey, event_id: UUID
) -> FigureEventUndone:
    """Undo of a tick, a choice, typed figures, an answer, or a file that was moved or forgotten."""
    return run_once(
        session,
        scope=f"imports.undo_figures:{event_id}",
        key=key,
        request={},
        result_type=FigureEventUndone,
        operation=lambda: FigureEventUndone(event_id=file_actions.undo(session, OWNER, event_id)),
    )
