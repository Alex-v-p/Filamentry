"""HTTP routes about the figures of a plate. Thin: validation and calls to the service."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.errors import NotFoundError
from filamentry.core.idempotency import IdempotencyKey, change_once
from filamentry.imports import figure_answers, figure_views, manual, views
from filamentry.imports.estimate_state import rows_by_id
from filamentry.imports.figure_schemas import (
    ChooseValueIn,
    ConfirmFiguresIn,
    FigureSetOut,
    ProjectAnswerIn,
    ShapeAnswerIn,
)
from filamentry.imports.schemas import PlateOut

router = APIRouter()


def _plate_of(session: SessionDep, estimate_id: UUID) -> UUID:
    row = rows_by_id(session, [estimate_id]).get(estimate_id)

    if row is None:
        raise NotFoundError("These figures do not exist.")

    return row.plate_id


@router.get("/plates/{plate_id}/figures")
def list_plate_figures(session: SessionDep, plate_id: UUID) -> list[FigureSetOut]:
    """Every set of figures of the plate: the ones in use first, then the newest."""
    manual.load_plate(session, plate_id)

    return [
        FigureSetOut.model_validate(one)
        for one in figure_views.figure_sets(session, [plate_id])[plate_id]
    ]


@router.post("/figures/{estimate_id}/confirm")
def confirm_figures(
    session: SessionDep, key: IdempotencyKey, estimate_id: UUID, answer: ConfirmFiguresIn
) -> PlateOut:
    """ "I sliced the plate as it is now". 409 `outcome_changed` when the page is out of date."""
    change_once(
        session,
        scope=f"imports.confirm_figures:{estimate_id}",
        key=key,
        request=answer,
        operation=lambda: figure_answers.confirm_figures(
            session, OWNER, [estimate_id, *answer.also], answer.outcome_key
        ),
    )

    return views.one_plate(session, _plate_of(session, estimate_id))


@router.post("/figures/{estimate_id}/use")
def use_figures(session: SessionDep, key: IdempotencyKey, estimate_id: UUID) -> PlateOut:
    """ "Use these figures". Only current ones can be used."""
    change_once(
        session,
        scope=f"imports.use_figures:{estimate_id}",
        key=key,
        request={},
        operation=lambda: manual.accept_estimate(session, OWNER, estimate_id),
    )

    return views.one_plate(session, _plate_of(session, estimate_id))


@router.post("/figures/{estimate_id}/shape-answer")
def answer_shape_question(
    session: SessionDep, key: IdempotencyKey, estimate_id: UUID, answer: ShapeAnswerIn
) -> PlateOut:
    """ "Is this the shape you sliced?" """
    change_once(
        session,
        scope=f"imports.shape_answer:{estimate_id}",
        key=key,
        request=answer,
        operation=lambda: figure_answers.answer_shape(session, OWNER, estimate_id, answer.answer),
    )

    return views.one_plate(session, _plate_of(session, estimate_id))


@router.post("/figures/{estimate_id}/choose-value")
def choose_figure_value(
    session: SessionDep, key: IdempotencyKey, estimate_id: UUID, answer: ChooseValueIn
) -> PlateOut:
    """One of two totals or print times that the file gives."""
    change_once(
        session,
        scope=f"imports.choose_value:{estimate_id}",
        key=key,
        request=answer,
        operation=lambda: figure_answers.choose_value(
            session, OWNER, estimate_id, answer.kind, answer.origin
        ),
    )

    return views.one_plate(session, _plate_of(session, estimate_id))


@router.post("/plates/{plate_id}/project-answer")
def answer_project_question(
    session: SessionDep, key: IdempotencyKey, plate_id: UUID, answer: ProjectAnswerIn
) -> PlateOut:
    """ "Which one is your project now?", for all plates that both files have."""
    change_once(
        session,
        scope=f"imports.project_answer:{plate_id}",
        key=key,
        request=answer,
        operation=lambda: figure_answers.answer_project(
            session, OWNER, plate_id, answer.new_file_id, is_new_file=answer.is_new_file
        ),
    )

    return views.one_plate(session, plate_id)
