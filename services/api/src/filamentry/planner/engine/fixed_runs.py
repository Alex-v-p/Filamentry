"""The best schedule for runs that are chosen already, or the rules that make it impossible."""

from collections.abc import Collection

from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.one_printer import OnePrinter, Schedule
from filamentry.planner.engine.optional_runs import Lateness, LeastLate
from filamentry.planner.engine.place_limits import place_blockers
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.printer_limits import certain_blockers, spread_over_printers
from filamentry.planner.engine.selection import Selection
from filamentry.planner.engine.time_limits import time_blockers
from filamentry.planner.engine.types import Blocker, Printer, UnplacedReason


def attempt(prepared: Prepared, run_ids: Collection[str], meter: Meter) -> Schedule:
    printer = only_printer(prepared, run_ids)

    if printer is None:
        return spread_over_printers(prepared, run_ids, meter)

    return OnePrinter(prepared, printer, run_ids, meter).solve()


def least_late_of(prepared: Prepared) -> LeastLate:
    """How late a set of runs is at best, on the printers there are."""

    def least_late(run_ids: set[str], budget: Meter) -> Lateness:
        if not run_ids and not prepared.problem.active:
            return Lateness(0, is_proven=True)

        if place_blockers(prepared, run_ids):
            return Lateness(None, is_proven=True)

        printer = only_printer(prepared, run_ids)

        if printer is not None:
            return Lateness(*OnePrinter(prepared, printer, run_ids, budget).least_late())

        best = spread_over_printers(prepared, run_ids, budget).best

        return Lateness(None if best is None else best.score.late, is_proven=False)

    return least_late


def schedule_or_block(prepared: Prepared, selection: Selection, meter: Meter) -> Schedule:
    """Runs that a must rule makes impossible drop out until the others fit."""
    while True:
        if not selection.run_ids and not prepared.problem.active:
            return Schedule(None)

        outcome = schedule_or_blockers(prepared, selection.run_ids, meter)

        if isinstance(outcome, Schedule):
            return outcome

        if not block(prepared, selection, outcome):
            # It is about the running print alone: leaving out more runs changes nothing.
            return Schedule(None, impossible=True)


def schedule_or_blockers(
    prepared: Prepared, run_ids: Collection[str], meter: Meter
) -> Schedule | list[Blocker]:
    """Blockers only when these runs certainly do not fit together."""
    found = place_blockers(prepared, run_ids)

    if found:
        return found

    printer = only_printer(prepared, run_ids)

    if printer is None:
        found = certain_blockers(prepared, run_ids, meter)

        if found:
            return found

        return _with_honest_reason(prepared, spread_over_printers(prepared, run_ids, meter))

    schedule = OnePrinter(prepared, printer, run_ids, meter).solve()

    if not schedule.impossible:
        return schedule

    if not prepared.horizon_is_enough:
        return _with_honest_reason(prepared, schedule)

    return time_blockers(prepared, printer, run_ids, meter)


def _with_honest_reason(prepared: Prepared, schedule: Schedule) -> Schedule:
    """Finding nothing before the end of a calendar that is too short proves nothing."""
    if schedule.best is not None or prepared.horizon_is_enough:
        return schedule

    return Schedule(None, why_none=UnplacedReason.BEYOND_HORIZON)


def block(prepared: Prepared, selection: Selection, found: list[Blocker]) -> bool:
    """Whether this leaves fewer runs to plan."""
    before = len(selection.run_ids)
    named = {blocker.deadline_id for blocker in selection.blockers}

    for blocker in found:
        if blocker.deadline_id is None or blocker.deadline_id not in named:
            selection.block(prepared, blocker)

    return len(selection.run_ids) < before


def only_printer(prepared: Prepared, run_ids: Collection[str]) -> Printer | None:
    """The printer to plan when no other one plays a part."""
    in_use = {active.printer_id for active in prepared.problem.active}

    for run_id in run_ids:
        in_use |= {printer.id for printer in prepared.printers_for(prepared.runs[run_id])}

    involved = [printer for printer in prepared.printers if printer.id in in_use]

    return involved[0] if len(involved) == 1 else None
