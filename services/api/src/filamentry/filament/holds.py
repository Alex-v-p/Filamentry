"""What keeps filament on one spool, each with what the page says about its print."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.filament.reading import spool_refs
from filamentry.filament.schemas_amounts import HoldOut
from filamentry.printer import service as printer
from filamentry.printer.contracts import AttemptState
from filamentry.spools import service as spools
from filamentry.spools.free_filament_types import Hold, HoldPhase


def holds_out(session: Session, spool_id: UUID, holds: Sequence[Hold]) -> list[HoldOut]:
    """In plan order as far as the plan says one, each with the other spools of its print."""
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
    other_phases = _phases_on(session, holds, of_print)

    def out(hold: Hold) -> HoldOut:
        print_id = hold.print_id

        if print_id is None:
            return HoldOut.model_validate(hold)

        answer = answers.get(print_id)

        return HoldOut.model_validate(hold).model_copy(
            update={
                "other_spools": [refs[other] for other in of_print[print_id] if other in refs],
                "started_at": None if answer is None else answer.started_at,
                "result": results.get(print_id),
                "other_phase": other_phases.get(print_id)
                if hold.phase is HoldPhase.ON_ANOTHER_SPOOL
                else None,
            }
        )

    return [out(hold) for hold in holds]


def _results(session: Session, holds: Sequence[Hold]) -> dict[UUID, AttemptState]:
    """By print. ``printer`` only tells the result of a print of a plate of the plan."""
    runs = [hold.planned_run_id for hold in holds if hold.planned_run_id is not None]

    if not runs:
        return {}

    return {one.attempt_id: one.state for one in printer.attempts_for_runs(session, runs)}


def _phases_on(
    session: Session, holds: Sequence[Hold], of_print: dict[UUID, list[UUID]]
) -> dict[UUID, HoldPhase]:
    """How far the prints of plates are that print from another spool, as those spools see it."""
    elsewhere = {
        hold.print_id
        for hold in holds
        if hold.phase is HoldPhase.ON_ANOTHER_SPOOL and hold.print_id is not None
    }
    others = {other for print_id in elsewhere for other in of_print[print_id]}

    if not others:
        return {}

    return {
        hold.print_id: hold.phase
        for free in spools.free_filament(session, others).values()
        for hold in free.holds
        if hold.print_id in elsewhere
    }
