"""Routes that decide about a plan: accepting, turning down, removing and earlier versions.

Undo is ``POST /planner/undo/{event_id}``, as for the other changes of the planner. Stopping a
project and opening it again are at ``/planner/items``.
"""

from uuid import UUID

from fastapi import APIRouter

from filamentry.activity.contracts import OWNER
from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.core.pagination import Limit, Offset, Page
from filamentry.planner import removing, versions
from filamentry.planner.accepting import accept, turn_down
from filamentry.planner.schemas_accept import (
    AcceptChange,
    AcceptedView,
    AcceptPlanRequest,
    PlanRemovedView,
    RemovePlanPreview,
    RemovePlanRequest,
    TurnDownRequest,
    TurnedDownView,
    VersionView,
)
from filamentry.planner.schemas_calculate import CalculationView
from filamentry.planner.schemas_plan import PlanSummaryView

router = APIRouter(prefix="/planner", tags=["planner"])


@router.post("/proposals/{plan_id}/accept")
def accept_plan(
    session: SessionDep, key: IdempotencyKey, plan_id: UUID, request: AcceptPlanRequest
) -> AcceptedView:
    """Reserves everything in the plan, or nothing. A 409 has one of the codes of
    ``PlanRefusal``."""
    return run_once(
        session,
        scope=f"planner.proposals.accept:{plan_id}",
        key=key,
        request=request,
        result_type=AcceptedView,
        operation=lambda: AcceptedView.of(
            accept.accept(
                session,
                OWNER,
                plan_id,
                seen_basis=request.basis,
                feasible_only=request.feasible_only,
                printed_before=[one.to_answer() for one in request.printed_before],
            )
        ),
    )


@router.post("/plan/accept-change")
def accept_change(session: SessionDep, key: IdempotencyKey, request: AcceptChange) -> AcceptedView:
    """The plan of a preview, made and accepted in one step."""
    return run_once(
        session,
        scope="planner.plan.accept_change",
        key=key,
        request=request,
        result_type=AcceptedView,
        operation=lambda: AcceptedView.of(
            accept.accept_change(session, OWNER, request.offer, fit=request.fit),
            undoable=request.fit is None,
        ),
    )


@router.post("/proposals/{plan_id}/turn-down")
def turn_down_plan(
    session: SessionDep, key: IdempotencyKey, plan_id: UUID, request: TurnDownRequest
) -> TurnedDownView:
    """ "Keep my plan". The draft stays."""

    def decide() -> TurnedDownView:
        turn_down.turn_down(session, OWNER, plan_id, seen_basis=request.basis)

        return TurnedDownView(plan_id=plan_id)

    return run_once(
        session,
        scope=f"planner.proposals.turn_down:{plan_id}",
        key=key,
        request=request,
        result_type=TurnedDownView,
        operation=decide,
    )


@router.get("/plan/remove")
def preview_plan_removal(session: SessionDep) -> RemovePlanPreview:
    """What removing the plan would free and leave alone. Changes nothing."""
    return removing.preview_removal(session)


@router.post("/plan/remove")
def remove_plan(
    session: SessionDep, key: IdempotencyKey, request: RemovePlanRequest
) -> PlanRemovedView:
    """Frees the plates that haven't started. It stops no print."""
    return run_once(
        session,
        scope="planner.plan.remove",
        key=key,
        request=request,
        result_type=PlanRemovedView,
        operation=lambda: removing.remove_plan(session, OWNER, request.plan_id),
    )


@router.get("/versions")
def list_versions(
    session: SessionDep, limit: Limit = 24, offset: Offset = 0
) -> Page[PlanSummaryView]:
    """Accepted plans and those that were turned down, newest first."""
    found, total = versions.list_versions(session, limit=limit, offset=offset)

    return Page(items=found, total=total, limit=limit, offset=offset)


@router.get("/versions/{plan_id}")
def get_version(session: SessionDep, plan_id: UUID) -> VersionView:
    return versions.read_version(session, plan_id)


@router.post("/versions/{plan_id}/propose", status_code=201)
def propose_version(session: SessionDep, key: IdempotencyKey, plan_id: UUID) -> CalculationView:
    """ "Propose this order again": calculates a proposal in that order."""
    return run_once(
        session,
        scope=f"planner.versions.propose:{plan_id}",
        key=key,
        request={},
        result_type=CalculationView,
        operation=lambda: versions.propose_again(session, OWNER, plan_id),
    )
