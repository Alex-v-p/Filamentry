"""Routes that calculate: proposals, previews, the nights, start now and which spool.

None of them reserves anything. Only a calculation of a proposal is stored.
"""

from datetime import time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from filamentry.core.database import SessionDep
from filamentry.core.idempotency import IdempotencyKey, run_once
from filamentry.planner.calculating import previews, requests
from filamentry.planner.explain import proposal
from filamentry.planner.schemas_calculate import (
    CalculationRequest,
    CalculationView,
    NightsRequest,
    PreviewRequest,
    PreviewView,
    ProposalView,
    SpoolChoicesView,
    StartNowView,
)
from filamentry.planner.spool_choices import spool_choices
from filamentry.planner.start_now import what_can_start

router = APIRouter(prefix="/planner", tags=["planner"])


@router.post("/calculations", status_code=201)
def start_calculation(
    session: SessionDep, key: IdempotencyKey, request: CalculationRequest
) -> CalculationView:
    """Calculates a proposal and replaces the one that is being calculated."""
    return run_once(
        session,
        scope="planner.calculations.start",
        key=key,
        request=request,
        result_type=CalculationView,
        operation=lambda: requests.start_calculation(session, request),
    )


@router.get("/calculations/{calculation_id}")
def get_calculation(session: SessionDep, calculation_id: UUID) -> CalculationView:
    return requests.read_calculation(session, calculation_id)


@router.post("/calculations/{calculation_id}/cancel")
def cancel_calculation(
    session: SessionDep, key: IdempotencyKey, calculation_id: UUID
) -> CalculationView:
    """Stops the app's own calculation. The accepted plan stays as it is."""
    return run_once(
        session,
        scope=f"planner.calculations.cancel:{calculation_id}",
        key=key,
        request={},
        result_type=CalculationView,
        operation=lambda: requests.cancel_calculation(session, calculation_id),
    )


@router.post("/calculations/{calculation_id}/longer", status_code=201)
def look_longer(session: SessionDep, key: IdempotencyKey, calculation_id: UUID) -> CalculationView:
    """The same calculation again, with five minutes."""
    return run_once(
        session,
        scope=f"planner.calculations.longer:{calculation_id}",
        key=key,
        request={},
        result_type=CalculationView,
        operation=lambda: requests.look_longer(session, calculation_id),
    )


@router.post("/nights", status_code=201)
def start_nights(
    session: SessionDep, key: IdempotencyKey, request: NightsRequest
) -> CalculationView:
    """The three night plans. Follow it as a calculation; the answer is in ``nights``."""
    return run_once(
        session,
        scope="planner.nights",
        key=key,
        request=request,
        result_type=CalculationView,
        operation=lambda: requests.start_nights(session, request),
    )


@router.get("/proposals/{plan_id}")
def get_proposal(session: SessionDep, plan_id: UUID) -> ProposalView:
    return proposal.read_proposal(session, plan_id)


@router.post("/previews")
def preview_change(session: SessionDep, request: PreviewRequest) -> PreviewView:
    """What the plan would become. Changes nothing."""
    return previews.preview(session, request.change)


@router.get("/start-now")
def get_start_now(
    session: SessionDep,
    back: time | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> StartNowView:
    """What could be printed now and is done by ``back``, a local time. It starts nothing."""
    return what_can_start(session, back, limit=limit)


@router.get("/plates/{run_id}/spools")
def get_spool_choices(
    session: SessionDep,
    run_id: UUID,
    also: Annotated[list[UUID] | None, Query(max_length=100)] = None,
) -> SpoolChoicesView:
    """The spools for one planned print, or for it and ``also`` together."""
    return spool_choices(session, [run_id, *(also or [])])
