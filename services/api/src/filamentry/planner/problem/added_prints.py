"""The records of planned prints that a calculation came up with: a second try, or another copy."""

from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.planner.models import RunRow
from filamentry.planner.plan_contracts import PlanRun


def add_missing_prints(session: Session, runs: Sequence[PlanRun]) -> None:
    """Adds the prints that have no record yet, under the identifier they have in the plan.

    A second try is added with the proposal: it is there because of what happened. Another copy is
    a wish in the draft, so it is added when the plan is accepted. Without its record a print can't
    be started, linked or followed. Doing it twice changes nothing.
    """
    known = set(
        session.scalars(select(RunRow.id).where(RunRow.id.in_([run.run_id for run in runs])))
    )
    missing = sorted(
        (run for run in runs if run.run_id not in known), key=lambda run: run.try_number
    )

    for run in missing:
        before = None

        if run.try_number > 1:
            before = session.scalar(
                select(RunRow.id).where(
                    RunRow.project_id == run.project_id,
                    RunRow.plate_id == run.plate_id,
                    RunRow.copy_number == run.copy_number,
                    RunRow.try_number == run.try_number - 1,
                )
            )

        session.execute(
            insert(RunRow)
            .values(
                id=run.run_id,
                project_id=run.project_id,
                plate_id=run.plate_id,
                copy_number=run.copy_number,
                try_number=run.try_number,
                retry_of_id=before,
                is_demo=run.is_demo,
                is_left_out=False,
                chosen_spools=[],
                created_at=utc_now(),
            )
            .on_conflict_do_nothing()
        )
