"""Keep only the scheduling rows and unstarted holds released by this queue change."""

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.core.errors import ConflictError
from filamentry.planner.accepting import holding, plan_rows
from filamentry.planner.accepting.applying import move_reservations
from filamentry.planner.builds import runs, snapshots
from filamentry.planner.plan_contracts import PlanState
from filamentry.planner.plan_models import PlanLineRow, PlanRow, PlanRunRow


class BeforeRemoval:
    def __init__(self, session: Session, project_id: UUID) -> None:
        self.held = holding.held_without_a_print(session)
        self.number = session.scalar(select(func.max(PlanRow.number)))
        planned = session.scalars(
            select(PlanRunRow)
            .join(PlanRow, PlanRow.id == PlanRunRow.plan_id)
            .where(PlanRow.state == PlanState.ACCEPTED, PlanRunRow.project_id == project_id)
        )
        self.planned = {row.id: snapshots.row_values(row) for row in planned}
        self.lines = [
            snapshots.row_values(row)
            for row in session.scalars(
                select(PlanLineRow).where(PlanLineRow.plan_run_id.in_(self.planned.keys()))
            )
        ]

    def released(self, session: Session) -> dict[str, Any]:
        kept = set(
            session.scalars(select(PlanRunRow.id).where(PlanRunRow.id.in_(self.planned.keys())))
        )
        dropped = self.planned.keys() - kept
        freed = self.held.keys() - holding.held_without_a_print(session).keys()
        if not dropped and not freed:
            return {}

        return {
            "number": self.number,
            "planned": [self.planned[key] for key in dropped],
            "lines": [one for one in self.lines if UUID(one["plan_run_id"]) in dropped],
            "released": holding.as_stored(line for key in freed for line in self.held[key]),
        }


def restore(session: Session, saved: dict[str, Any]) -> None:
    if not saved:
        return

    if saved["number"] != session.scalar(select(func.max(PlanRow.number))):
        raise ConflictError("The schedule changed. Return this work to the queue without a time.")

    planned = [snapshots.from_values(PlanRunRow, row) for row in saved["planned"]]
    held = holding.read_lines(saved["released"])
    if runs.started_runs(session, [line.planned_run_id for line in held]):
        raise ConflictError("A print has started. Review its filament before restoring this work.")

    if planned:
        plan_id = planned[0].plan_id
        plan = plan_rows.plan_row(session, plan_id)
        if plan.state == PlanState.FINISHED:
            plan_rows.open_again(session, plan_id, PlanState.ACCEPTED)
        elif plan.state != PlanState.ACCEPTED:
            raise ConflictError("The schedule changed. Return this work to the queue first.")

        session.add_all(planned)
        session.flush()
        session.add_all(snapshots.from_values(PlanLineRow, row) for row in saved["lines"])
        session.flush()

    if held:
        move_reservations(session, OWNER, release=[], reserve=held, models=())
