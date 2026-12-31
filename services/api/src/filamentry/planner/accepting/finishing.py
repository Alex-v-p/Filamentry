"""Ending a plan of which every plate is good or left out by the owner."""

from collections import defaultdict
from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import APP
from filamentry.activity.sentences import counted
from filamentry.planner import plan_store
from filamentry.planner.accepting import history, holding, plan_rows
from filamentry.planner.accepting.applying import move_reservations
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import PlanState
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState, AttemptSummary


def finish_if_done(session: Session, at: datetime) -> bool:
    """Requires ``lock_planner``. A colour on "Don't know yet" keeps its grams afterwards."""
    plan = plan_store.accepted_plan(session)

    if plan is None:
        return False

    # A plate that the planner left out doesn't belong to the plan.
    planned = history.planned(plan)
    run_ids = {run.run_id for run in planned}
    finished = finished_runs(session, run_ids)

    if run_ids - finished - _left_out(session, run_ids):
        return False

    models = history.models_of(session, planned)
    held = holding.held_without_a_print(session)

    if held:
        # Of plates that the owner left out after accepting: nothing waits for them any more.
        move_reservations(session, APP, release=held.keys(), models=models)

    plan_rows.close(session, plan.plan_id, PlanState.FINISHED, at)

    # Nothing is left because its projects were stopped: that has an entry already.
    if planned:
        what = history.names(models)
        history.record(
            session,
            APP,
            plan,
            action="plan.finished",
            sentence=t"Finished the plan for {what}",
            detail=f"{len(finished)} of {counted(len(planned), 'plate')} printed.",
            items=(*models, history.plan_item(plan)),
        )

    return True


def finished_runs(session: Session, run_ids: Collection[UUID]) -> set[UUID]:
    """Those that are confirmed as good, also by a second try. A partly good print isn't, unless
    its project has all it needs."""
    asked = set(run_ids)
    tries = _tries(session, asked)
    attempts: defaultdict[UUID, list[AttemptSummary]] = defaultdict(list)

    for attempt in printer.attempts_for_runs(
        session, sorted({one for of_run in tries.values() for one in of_run})
    ):
        if attempt.planned_run_id is not None:
            attempts[attempt.planned_run_id].append(attempt)

    complete = _of_finished_projects(session, asked)

    return {
        run_id
        for run_id in asked
        if any(
            _is_good(attempt, is_complete=run_id in complete)
            for one in tries.get(run_id, {run_id})
            for attempt in attempts[one]
        )
    }


def _is_good(attempt: AttemptSummary, *, is_complete: bool) -> bool:
    if attempt.state is not AttemptState.SUCCEEDED or not attempt.usage_confirmed:
        return False

    return is_complete or not any(content.failed for content in attempt.contents)


def _tries(session: Session, run_ids: Collection[UUID]) -> dict[UUID, set[UUID]]:
    """Each planned print with the later tries of the same copy."""
    asked = session.scalars(select(RunRow).where(RunRow.id.in_(run_ids))).all()
    plate_ids = {run.plate_id for run in asked}
    of_plates = session.scalars(select(RunRow).where(RunRow.plate_id.in_(plate_ids))).all()

    return {
        run.id: {
            run.id,
            *(
                other.id
                for other in of_plates
                if run.project_id is not None
                and (other.project_id, other.plate_id, other.copy_number)
                == (run.project_id, run.plate_id, run.copy_number)
                and other.try_number > run.try_number
            ),
        }
        for run in asked
    }


def _left_out(session: Session, run_ids: Collection[UUID]) -> set[UUID]:
    return set(
        session.scalars(
            select(RunRow.id).where(RunRow.id.in_(run_ids), RunRow.is_left_out.is_(True))
        )
    )


def _of_finished_projects(session: Session, run_ids: Collection[UUID]) -> set[UUID]:
    return set(
        session.scalars(
            select(RunRow.id)
            .join(ProjectRow, ProjectRow.id == RunRow.project_id)
            .where(RunRow.id.in_(run_ids), ProjectRow.state == "finished")
        )
    )
