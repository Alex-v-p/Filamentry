"""Earlier versions: accepted plans, and those that were turned down."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.planner import draft, plan_store
from filamentry.planner.accepting.finishing import finished_runs
from filamentry.planner.accepting.holding import started_runs
from filamentry.planner.calculating import requests
from filamentry.planner.explain import plan_views
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import (
    CauseCode,
    DraftKind,
    PlanRefusal,
    PlanRun,
    PlanState,
    SeenNote,
    StoredPlan,
)
from filamentry.planner.plan_models import PlanRow, SeenNoteRow
from filamentry.planner.schemas_accept import ProposeAgain, VersionView
from filamentry.planner.schemas_calculate import CalculationRequest, CalculationView
from filamentry.planner.schemas_draft import DraftChange, ProjectFirstChange, SpoolChange
from filamentry.planner.schemas_plan import CauseView, PlanSummaryView, TotalsView
from filamentry.spools import service as spools

# A proposal that was replaced by a newer one never became a version.
_IS_VERSION = or_(PlanRow.number.is_not(None), PlanRow.state == PlanState.TURNED_DOWN)


def list_versions(
    session: Session, *, limit: int, offset: int
) -> tuple[list[PlanSummaryView], int]:
    """The newest first, and how many there are."""
    total = session.scalar(select(func.count()).select_from(PlanRow).where(_IS_VERSION)) or 0
    decided_at = func.coalesce(PlanRow.accepted_at, PlanRow.closed_at)
    plan_ids = session.scalars(
        select(PlanRow.id)
        .where(_IS_VERSION)
        .order_by(decided_at.desc(), PlanRow.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    return [plan_views.summary_of(session, _version(session, one)) for one in plan_ids], total


def read_version(session: Session, plan_id: UUID) -> VersionView:
    plan = _version(session, plan_id)
    before = _compared_with(session, plan)

    return VersionView(
        summary=plan_views.summary_of(session, plan),
        causes=[CauseView(code=one.code, facts=one.facts) for one in plan.causes],
        is_first=before is None,
        before=None if before is None else TotalsView.model_validate(before.totals),
        moves=[] if before is None else plan_views.moves_between(session, before, plan),
        rows=plan_views.rows_of(session, plan),
        days=plan_views.days_of(session, plan),
        kept_risk_at=_risk_kept_at(session, plan),
        propose_again=None if plan.state is PlanState.ACCEPTED else _can_propose(session, plan),
    )


def propose_again(session: Session, actor: Actor, plan_id: UUID) -> CalculationView:
    """One proposal in that order, without its finished plates. The draft only gets the choices
    that differ, and no pins.

    The calculation gets the version as ``proposal_id``, and takes the order from it.
    """
    plan_store.lock_planner(session)
    plan = _version(session, plan_id)
    waiting = _still_to_print(session, plan)

    if plan.state is PlanState.ACCEPTED or not waiting:
        raise ConflictError(
            "Nothing of this plan can be planned again.", code=PlanRefusal.NOTHING_PLANNED
        )

    changes = _choices_that_differ(session, plan, waiting)

    if changes:
        draft.change_draft(session, changes)

    return requests.start_calculation(
        session, CalculationRequest(cause=CauseCode.EARLIER_VERSION, proposal_id=plan_id)
    )


def _version(session: Session, plan_id: UUID) -> StoredPlan:
    plan = plan_store.read_plan(session, plan_id)

    if plan is None or (plan.number is None and plan.state is not PlanState.TURNED_DOWN):
        raise NotFoundError("This version does not exist.")

    return plan


def _compared_with(session: Session, plan: StoredPlan) -> StoredPlan | None:
    """The plan in use when this one was made. An accepted one that was made without a plan is
    compared with the version accepted before it."""
    if plan.previous_plan_id is not None:
        return plan_store.read_plan(session, plan.previous_plan_id)

    if plan.number is None:
        return None

    before_id = session.scalar(
        select(PlanRow.id)
        .where(PlanRow.number < plan.number, PlanRow.state != PlanState.UNDONE)
        .order_by(PlanRow.number.desc())
        .limit(1)
    )

    return None if before_id is None else plan_store.read_plan(session, before_id)


def _risk_kept_at(session: Session, plan: StoredPlan) -> datetime | None:
    """When "Keep the plan" was said about one of its prints, while this was the plan."""
    if plan.accepted_at is None:
        return None

    said = select(func.min(SeenNoteRow.created_at)).where(
        SeenNoteRow.note == SeenNote.RETRY_RISK,
        SeenNoteRow.key.in_([str(run.run_id) for run in plan.runs]),
        SeenNoteRow.created_at >= plan.accepted_at,
    )

    if plan.closed_at is not None:
        said = said.where(SeenNoteRow.created_at <= plan.closed_at)

    return session.scalar(said)


def _can_propose(session: Session, plan: StoredPlan) -> ProposeAgain:
    planned = {run.run_id for run in plan.runs if run.place is not None}

    return ProposeAgain(
        can_propose=bool(_still_to_print(session, plan)),
        printed_since=len(finished_runs(session, planned)),
    )


def _still_to_print(session: Session, plan: StoredPlan) -> list[PlanRun]:
    """In the order of the version: planned then, no print yet, and still on the planning list."""
    planned = [run for run in plan.runs if run.place is not None]
    run_ids = {run.run_id for run in planned}
    listed = set(
        session.scalars(
            select(RunRow.id)
            .outerjoin(ProjectRow, ProjectRow.id == RunRow.project_id)
            .where(
                RunRow.id.in_(run_ids),
                RunRow.is_left_out.is_(False),
                or_(RunRow.project_id.is_(None), ProjectRow.state == "open"),
            )
        )
    )
    waiting = listed - started_runs(session, listed)

    return [run for run in planned if run.run_id in waiting]


def _choices_that_differ(
    session: Session, plan: StoredPlan, waiting: list[PlanRun]
) -> list[DraftChange]:
    """The spools of the version where the accepted plan has another one, as far as they can still
    get something new, and the project that went first."""
    accepted = plan_store.accepted_plan(session)
    now = {
        (run.run_id, line.channel): line.spool_id
        for run in (accepted.runs if accepted else ())
        for line in run.lines
    }
    stock = spools.stock_for_plan(session, planned_runs=[run.run_id for run in waiting])
    changes: list[DraftChange] = [
        SpoolChange(
            kind=DraftKind.SPOOL, run_id=run.run_id, channel=line.channel, spool_id=line.spool_id
        )
        for run in waiting
        for line in run.lines
        if line.spool_id is not None
        and now.get((run.run_id, line.channel)) != line.spool_id
        and line.spool_id in stock
        and stock[line.spool_id].why_not_new is None
    ]
    first_now = None if accepted is None else accepted.first_project_id

    if plan.first_project_id != first_now:
        changes.append(
            ProjectFirstChange(kind=DraftKind.PROJECT_FIRST, project_id=plan.first_project_id)
        )

    return changes
