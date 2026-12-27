"""Routes for "Print again" and "Plan a print". Nothing here starts a print."""

from uuid import UUID

from fastapi import APIRouter

from filamentry.auth.dependencies import OwnerDep
from filamentry.catalogue import print_again
from filamentry.catalogue.schemas_print_again import (
    AddedToPlan,
    AddToPlan,
    PrintAgain,
    PrintWish,
    SavedFigures,
    SaveFigures,
)
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once

router = APIRouter()


@router.post("/models/{model_id}/print-again")
def work_out_print_again(session: SessionDep, model_id: UUID, wish: PrintWish) -> PrintAgain:
    """Everything the drawer shows for these choices. Writes nothing."""
    return print_again.print_again(session, model_id, wish)


@router.post("/models/{model_id}/print-again/plan-item", status_code=201)
def add_print_to_plan(
    session: SessionDep, actor: OwnerDep, model_id: UUID, key: IdempotencyKey, request: AddToPlan
) -> AddedToPlan:
    """One planning item, also after a double click. A 409 has a code of ``NeedCode``, one of the
    planner's ``ItemRefusal``, or ``changed_meanwhile``."""

    def add() -> AddedToPlan:
        added = print_again.add_to_plan(session, actor, model_id, request.wish, request.basis)

        return AddedToPlan(project_id=added.project_id, run_ids=list(added.run_ids))

    return run_once(
        session,
        scope=f"catalogue.print_again:{model_id}",
        key=key,
        request=request,
        result_type=AddedToPlan,
        operation=add,
    )


@router.post("/models/{model_id}/print-again/figures")
def save_typed_figures(
    session: SessionDep, actor: OwnerDep, model_id: UUID, key: IdempotencyKey, request: SaveFigures
) -> SavedFigures:
    """ "Save figures", with the plates of the revision that the drawer shows."""
    return run_once(
        session,
        scope=f"catalogue.save_figures:{model_id}",
        key=key,
        request=request,
        result_type=SavedFigures,
        operation=lambda: print_again.save_figures(
            session, actor, model_id, request.wish, request.figures_basis
        ),
    )
