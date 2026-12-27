"""What keeps filament on one spool, each with what the page says about its print."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.plan_port import plan
from filamentry.core.plan_schemas import PlannedPrintOut
from filamentry.filament.reading import spool_refs
from filamentry.filament.schemas_amounts import HoldOut
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState, PrintAnswers
from filamentry.spools import service as spools
from filamentry.spools.free_filament_types import Hold, HoldPhase


def holds_out(session: Session, spool_id: UUID, holds: Sequence[Hold]) -> list[HoldOut]:
    """The plates of the accepted plan in its order, then the rest. Each with the other spools of
    its print."""
    print_ids = {hold.print_id for hold in holds if hold.print_id is not None}
    of_print = {
        print_id: list(
            dict.fromkeys(
                one.spool_id
                for one in spools.spools_of_print(session, print_id)
                if one.spool_id is not None and one.spool_id != spool_id
            )
        )
        for print_id in print_ids
    }
    refs = spool_refs(session, {other for others in of_print.values() for other in others})
    answers = printer.print_answers(session, print_ids)
    results = _results(session, holds)
    planned = plan().planned_runs(
        session, {hold.planned_run_id for hold in holds if hold.planned_run_id is not None}
    )

    def place(hold: Hold) -> tuple[bool, int]:
        found = None if hold.planned_run_id is None else planned.get(hold.planned_run_id)

        return found is None, 0 if found is None else found.place

    def out(hold: Hold) -> HoldOut:
        found = None if hold.planned_run_id is None else planned.get(hold.planned_run_id)
        of_plan = None if found is None else PlannedPrintOut.model_validate(found)
        print_id = hold.print_id

        if print_id is None:
            return HoldOut.model_validate(hold).model_copy(update={"planned": of_plan})

        answer = answers.get(print_id)

        return HoldOut.model_validate(hold).model_copy(
            update={
                "planned": of_plan,
                "other_spools": [refs[other] for other in of_print[print_id] if other in refs],
                "started_at": None if answer is None else answer.started_at,
                "result": results.get(print_id),
                "other_phase": _phase_of(answer)
                if answer is not None and hold.phase is HoldPhase.ON_ANOTHER_SPOOL
                else None,
            }
        )

    return [out(hold) for hold in sorted(holds, key=place)]


def _results(session: Session, holds: Sequence[Hold]) -> dict[UUID, AttemptState]:
    """By print. ``printer`` only tells the result of a print of a plate of the plan."""
    runs = [hold.planned_run_id for hold in holds if hold.planned_run_id is not None]

    if not runs:
        return {}

    return {one.attempt_id: one.state for one in printer.attempts_for_runs(session, runs)}


def _phase_of(answer: PrintAnswers) -> HoldPhase:
    """How far a print from another spool is. From the print itself: that spool needn't hold
    anything for it any more, as after a weighing, while the print still waits."""
    if answer.is_running:
        return HoldPhase.RUNNING

    return HoldPhase.CONFIRMED if answer.usage_confirmed else HoldPhase.ENDED
