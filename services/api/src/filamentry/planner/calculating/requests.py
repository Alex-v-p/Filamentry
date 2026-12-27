"""Asking for a calculation, looking how it goes, and stopping it."""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.errors import NotFoundError
from filamentry.core.jobs import Job, JobStatus, enqueue, request_cancel
from filamentry.planner import plan_store
from filamentry.planner.calculating.limits import LIMIT_S, LONGER_LIMIT_S
from filamentry.planner.calculating.run import CALCULATE_JOB
from filamentry.planner.plan_contracts import (
    BUSY_STATES,
    CalculationKind,
    CalculationOutcome,
    CalculationState,
)
from filamentry.planner.plan_models import CalculationRow
from filamentry.planner.schemas_calculate import (
    CalculationRequest,
    CalculationView,
    NightsRequest,
    NightsView,
    NoPlanView,
)
from filamentry.planner.schemas_plan import NightSwitchesView

# A run that nobody finished isn't a verdict on the calculation, so only those start it again.
_TRIES = 1


def start_calculation(session: Session, request: CalculationRequest) -> CalculationView:
    """Replaces a proposal that is being calculated. Nothing is reserved."""
    request = _like_the_proposal(session, request)

    return _start(session, CalculationKind.PROPOSAL, request.model_dump(mode="json"), LIMIT_S)


def start_nights(session: Session, request: NightsRequest) -> CalculationView:
    """The three night plans at once. It leaves a proposal that is being calculated alone."""
    return _start(session, CalculationKind.NIGHTS, request.model_dump(mode="json"), LIMIT_S)


def _like_the_proposal(session: Session, request: CalculationRequest) -> CalculationRequest:
    """ "Calculate again" on a proposal keeps its night switches and what it is about."""
    if request.proposal_id is None:
        return request

    proposal = plan_store.read_plan(session, request.proposal_id)

    if proposal is None:
        raise NotFoundError("This proposal does not exist.")

    switches = proposal.night_switches

    return request.model_copy(
        update={
            "project_id": request.project_id or proposal.about_project_id,
            "plate_id": request.plate_id or proposal.about_plate_id,
            "night_switches": request.night_switches
            or (None if switches is None else NightSwitchesView.model_validate(switches)),
        }
    )


def _start(
    session: Session, kind: CalculationKind, request: dict[str, Any], limit_s: int
) -> CalculationView:
    # Two devices that ask at the same moment wait for each other here: the second one replaces
    # the first.
    plan_store.lock_planner(session)
    now = utc_now()

    for busy in session.scalars(
        select(CalculationRow)
        .where(CalculationRow.kind == kind, CalculationRow.state.in_(BUSY_STATES))
        .execution_options(populate_existing=True)
    ):
        _end(session, busy, CalculationState.REPLACED, now)

    session.flush()
    row = CalculationRow(kind=kind, request=request, limit_s=limit_s)
    session.add(row)
    session.flush()
    row.job_id = enqueue(
        session, CALCULATE_JOB, {"calculation_id": str(row.id)}, max_attempts=_TRIES
    )
    session.flush()

    return view_of(session, row)


def _end(session: Session, row: CalculationRow, state: CalculationState, at: datetime) -> None:
    row.state = state
    row.ended_at = at

    if row.job_id is not None:
        request_cancel(session, row.job_id)


def read_calculation(session: Session, calculation_id: UUID) -> CalculationView:
    return view_of(session, _row(session, calculation_id))


def cancel_calculation(session: Session, calculation_id: UUID) -> CalculationView:
    """One that is over stays as it ended."""
    plan_store.lock_planner(session)
    row = _row(session, calculation_id)

    if row.state in BUSY_STATES:
        _end(session, row, CalculationState.CANCELLED, utc_now())
        session.flush()

    return view_of(session, row)


def look_longer(session: Session, calculation_id: UUID) -> CalculationView:
    """Starts the same calculation again, with five minutes."""
    row = _row(session, calculation_id)

    return _start(session, CalculationKind(row.kind), row.request, LONGER_LIMIT_S)


def _row(session: Session, calculation_id: UUID) -> CalculationRow:
    row = session.get(CalculationRow, calculation_id, populate_existing=True)

    if row is None:
        raise NotFoundError("This calculation does not exist.")

    return row


# --- How it goes ----------------------------------------------------------------------------------


def view_of(session: Session, row: CalculationRow) -> CalculationView:
    result = row.result or {}
    state = _state_of(session, row)
    no_plan = result.get("no_plan")
    nights = result.get("nights")
    proposal_id = result.get("proposal_id")

    return CalculationView(
        calculation_id=row.id,
        kind=CalculationKind(row.kind),
        state=state,
        used_s=_used_s(row),
        limit_s=row.limit_s,
        outcome=None if row.outcome is None else CalculationOutcome(row.outcome),
        proposal_id=None if proposal_id is None else UUID(proposal_id),
        is_proven=result.get("is_proven"),
        draft_was_saved=result.get("draft_was_saved", False),
        no_plan=None if no_plan is None else NoPlanView.model_validate(no_plan),
        nights=None if nights is None else NightsView.model_validate(nights),
        replaced_by=_replaced_by(session, row, state),
    )


def _state_of(session: Session, row: CalculationRow) -> CalculationState:
    """A job that was given up, because it lost too many workers, can't write that down here."""
    state = CalculationState(row.state)

    if state not in BUSY_STATES or row.job_id is None:
        return state

    is_given_up = session.scalar(
        select(Job.id).where(
            Job.id == row.job_id, Job.status.in_([JobStatus.FAILED, JobStatus.CANCELLED])
        )
    )

    return state if is_given_up is None else CalculationState.FAILED


def _used_s(row: CalculationRow) -> int:
    """The time used, never how far it is."""
    if row.started_at is None:
        return 0

    used_s = int(((row.ended_at or utc_now()) - row.started_at).total_seconds())

    return min(max(used_s, 0), row.limit_s)


def _replaced_by(session: Session, row: CalculationRow, state: CalculationState) -> UUID | None:
    if state is not CalculationState.REPLACED:
        return None

    return session.scalar(
        select(CalculationRow.id)
        .where(CalculationRow.kind == row.kind, CalculationRow.created_at > row.created_at)
        .order_by(CalculationRow.created_at.desc(), CalculationRow.id.desc())
        .limit(1)
    )
