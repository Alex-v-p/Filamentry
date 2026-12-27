"""Earlier versions: accepted plans, and those that were turned down."""

from collections.abc import Mapping
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.planner import draft, plan_store
from filamentry.planner.accepting.finishing import finished_runs
from filamentry.planner.accepting.holding import started_runs
from filamentry.planner.calculating import requests
from filamentry.planner.explain import plan_views
from filamentry.planner.models import ProjectPlateRow, ProjectRow, RunRow
from filamentry.planner.plan_contracts import (
    CauseCode,
    DraftKind,
    LeftOutBy,
    PlanRefusal,
    PlanRun,
    PlanState,
    SeenNote,
    StoredPlan,
    draft_field,
)
from filamentry.planner.plan_models import DraftChangeRow, PlanRow, SeenNoteRow
from filamentry.planner.schemas_accept import ProposeAgain, VersionView
from filamentry.planner.schemas_calculate import CalculationRequest, CalculationView
from filamentry.planner.schemas_draft import (
    DraftChange,
    LeftOutChange,
    ProjectFirstChange,
    SpoolChange,
)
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
    return _without_a_print(session, [run for run in plan.runs if run.place is not None])


def _without_a_print(session: Session, runs: list[PlanRun]) -> list[PlanRun]:
    """Those that can be planned now, also when the owner has left them out since."""
    listed = set(
        session.scalars(
            select(RunRow.id)
            .outerjoin(ProjectRow, ProjectRow.id == RunRow.project_id)
            .outerjoin(
                ProjectPlateRow,
                and_(
                    ProjectPlateRow.project_id == RunRow.project_id,
                    ProjectPlateRow.plate_id == RunRow.plate_id,
                ),
            )
            .where(
                RunRow.id.in_([run.run_id for run in runs]),
                or_(RunRow.project_id.is_(None), ProjectRow.state == "open"),
                ProjectPlateRow.is_removed.is_not(True),
            )
        )
    )
    waiting = listed - started_runs(session, listed)

    return [run for run in runs if run.run_id in waiting]


def _choices_that_differ(
    session: Session, plan: StoredPlan, waiting: list[PlanRun]
) -> list[DraftChange]:
    """The spools of the version where another one is planned or chosen now, as far as they can
    still get something new, what the owner left out, and the project that went first."""
    accepted = plan_store.accepted_plan(session)
    drafted = {row.field: row.value for row in session.scalars(select(DraftChangeRow))}
    now = {
        (run.run_id, line.channel): line.spool_id
        for run in (accepted.runs if accepted else ())
        for line in run.lines
    }

    for value in drafted.values():
        if value["kind"] == DraftKind.SPOOL:
            chosen_id = value["spool_id"]
            now[UUID(value["run_id"]), value["channel"]] = chosen_id and UUID(chosen_id)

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
    changes += _left_out_differently(session, plan, waiting, drafted)
    first_now = None if accepted is None else accepted.first_project_id
    first_drafted = drafted.get(draft_field(DraftKind.PROJECT_FIRST))

    if first_drafted is not None:
        first_id = first_drafted["project_id"]
        first_now = first_id and UUID(first_id)

    if plan.first_project_id != first_now and _can_go_first(session, plan.first_project_id):
        changes.append(
            ProjectFirstChange(kind=DraftKind.PROJECT_FIRST, project_id=plan.first_project_id)
        )

    return changes


def _can_go_first(session: Session, project_id: UUID | None) -> bool:
    """A project that isn't open any more has nothing to plan. None: the planner mixes them."""
    if project_id is None:
        return True

    project = session.get(ProjectRow, project_id, populate_existing=True)

    return project is not None and project.state == "open"


def _left_out_differently(
    session: Session,
    plan: StoredPlan,
    waiting: list[PlanRun],
    drafted: Mapping[str, Any],
) -> list[DraftChange]:
    """What the owner had left out then goes out again, and what was planned then comes back."""
    owner_left_out = [
        run for run in plan.runs if run.left_out is not None and run.left_out.by is LeftOutBy.OWNER
    ]
    then = dict.fromkeys((run.run_id for run in waiting), False)
    then |= dict.fromkeys((one.run_id for one in _without_a_print(session, owner_left_out)), True)
    stored = {
        run.id: run.is_left_out
        for run in session.scalars(select(RunRow).where(RunRow.id.in_(then)))
    }

    def is_out_now(run_id: UUID) -> bool:
        change = drafted.get(draft_field(DraftKind.LEFT_OUT, run_id))

        return stored[run_id] if change is None else bool(change["is_left_out"])

    return [
        LeftOutChange(kind=DraftKind.LEFT_OUT, run_id=run_id, is_left_out=was_out)
        for run_id, was_out in then.items()
        if is_out_now(run_id) != was_out
    ]
