"""The planned prints of a project: one row per copy and try, with an ID that never changes."""

from collections import defaultdict
from collections.abc import Sequence
from uuid import UUID, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.planner.models import ProjectPlateRow, RunRow
from filamentry.planner.plan_contracts import LeftOutBy, PlanRun
from filamentry.printer import service as printer


def run_id_of(project_id: UUID, plate_id: UUID, copy_number: int, try_number: int) -> UUID:
    """The ID of a planned print that isn't stored yet. The same print always gets the same one, so
    a proposal can name it before it exists."""
    return uuid5(project_id, f"{plate_id}:{copy_number}:{try_number}")


def runs_of(session: Session, project_id: UUID, plate_id: UUID) -> list[RunRow]:
    return list(
        session.scalars(
            select(RunRow)
            .where(RunRow.project_id == project_id, RunRow.plate_id == plate_id)
            .order_by(RunRow.copy_number, RunRow.try_number)
            .execution_options(populate_existing=True)
        )
    )


def started_runs(session: Session, run_ids: Sequence[UUID]) -> set[UUID]:
    """Those that have a print, whatever became of it."""
    return {
        attempt.planned_run_id
        for attempt in printer.attempts_for_runs(session, run_ids)
        if attempt.planned_run_id is not None
    }


def started_copies(session: Session, project_id: UUID, plate_id: UUID) -> int:
    """Printed or printing: a plate never has fewer copies than this."""
    runs = runs_of(session, project_id, plate_id)
    started = started_runs(session, [run.id for run in runs])

    return len({run.copy_number for run in runs if run.id in started})


def match_copies(session: Session, plate: ProjectPlateRow, *, is_demo: bool) -> None:
    """Makes the missing planned prints of this plate, and drops those it has too many.

    What started stays. Of the others the owner's own go before those that a calculation added, as
    in ``problem.book``. A dropped print may still have filament: accepting gives that back.
    """
    runs = runs_of(session, plate.project_id, plate.plate_id)
    started = started_runs(session, [run.id for run in runs])
    by_copy: defaultdict[int, list[RunRow]] = defaultdict(list)

    for run in runs:
        by_copy[run.copy_number].append(run)

    def order(number: int) -> tuple[bool, bool, int]:
        first = by_copy[number][0]
        is_calculated = first.id == run_id_of(plate.project_id, plate.plate_id, number, 1)

        return (not any(run.id in started for run in by_copy[number]), is_calculated, number)

    for number in sorted(by_copy, key=order)[plate.copies :]:
        # A copy that started is never one of these: ``copies`` counts it.
        for run in by_copy[number]:
            session.delete(run)

    following = max(by_copy, default=0) + 1
    session.add_all(
        RunRow(
            id=run_id_of(plate.project_id, plate.plate_id, number, 1),
            project_id=plate.project_id,
            plate_id=plate.plate_id,
            copy_number=number,
            is_demo=is_demo,
        )
        for number in range(following, following + plate.copies - len(by_copy))
    )
    session.flush()


def store_planned(session: Session, runs: Sequence[PlanRun]) -> None:
    """For accepting, before the draft is stored: the planned prints that a calculation added, such
    as a second try, become rows. Doing it again changes nothing."""
    known = set(
        session.scalars(select(RunRow.id).where(RunRow.id.in_([run.run_id for run in runs])))
    )

    for run in sorted(runs, key=lambda one: one.try_number):
        if run.run_id in known or run.project_id is None:
            continue

        before = session.scalar(
            select(RunRow.id).where(
                RunRow.project_id == run.project_id,
                RunRow.plate_id == run.plate_id,
                RunRow.copy_number == run.copy_number,
                RunRow.try_number == run.try_number - 1,
            )
        )
        session.add(
            RunRow(
                id=run.run_id,
                project_id=run.project_id,
                plate_id=run.plate_id,
                copy_number=run.copy_number,
                try_number=run.try_number,
                retry_of_id=before,
                is_demo=run.is_demo,
                is_left_out=run.left_out is not None and run.left_out.by is LeftOutBy.OWNER,
            )
        )
        session.flush()
