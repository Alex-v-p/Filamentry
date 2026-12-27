"""Which print a reminder waits for: named by itself, or by the plate it is a print of."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.planner.plan_models import ReminderRow
from filamentry.printer import service as printer


def prints_waited_for(session: Session, rows: Sequence[ReminderRow]) -> dict[UUID, UUID]:
    """The attempt of each reminder. One whose plate has no print yet is left out."""
    run_ids = [row.run_id for row in rows if row.run_id is not None]
    by_run = {
        one.planned_run_id: one.attempt_id for one in printer.attempts_for_runs(session, run_ids)
    }
    found: dict[UUID, UUID] = {}

    for row in rows:
        attempt_id = row.attempt_id if row.run_id is None else by_run.get(row.run_id)

        if attempt_id is not None:
            found[row.id] = attempt_id

    return found
