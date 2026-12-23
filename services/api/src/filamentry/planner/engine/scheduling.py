"""From the runs that can be planned to a schedule, or to what is in the way.

Everything is tried together first. Only when that is late or impossible does it matter which
runs are optional: then the needed ones are planned alone, and ``optional_runs`` adds as many of
the others as leave the needed ones where they are.
"""

from collections.abc import Collection
from dataclasses import replace

from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.one_printer import OnePrinter, Schedule
from filamentry.planner.engine.optional_runs import most_optional_runs
from filamentry.planner.engine.place_limits import place_blockers
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.printer_limits import certain_blockers, spread_over_printers
from filamentry.planner.engine.selection import Selection
from filamentry.planner.engine.time_limits import time_blockers
from filamentry.planner.engine.types import (
    Blocker,
    BlockerKind,
    Level,
    Printer,
    Unplaced,
    UnplacedReason,
)

_LEAST_STEPS = 2_000


def schedule_runs(prepared: Prepared, selection: Selection, meter: Meter) -> Schedule:
    """The best schedule for the selected runs. Runs that a must rule makes impossible drop out."""
    optional = selection.run_ids - prepared.needed

    if not optional:
        return _with_run_levels(_schedule_or_block(prepared, selection, meter), selection)

    if not place_blockers(prepared, selection.run_ids):
        together = _attempt(prepared, selection.run_ids, meter)

        # Nothing is late, so nothing can be less late without the optional runs.
        if together.best is not None and together.best.score.late == 0:
            return _with_run_levels(together, selection)

    selection.run_ids -= optional
    needed = _schedule_or_block(prepared, selection, meter)

    return _add_optional_runs(prepared, selection, optional, needed, meter)


def _add_optional_runs(
    prepared: Prepared, selection: Selection, optional: set[str], needed: Schedule, meter: Meter
) -> Schedule:
    """As many optional runs as fit without making the needed ones later."""
    planned = set(selection.run_ids)
    waits_for_blocked = prepared.with_dependents(selection.unplaced) & optional
    candidates = optional - waits_for_blocked
    is_undecided = needed.best is None and bool(planned) and not needed.impossible

    for run_id in sorted(waits_for_blocked):
        waits_for = tuple(sorted(prepared.waits_for[run_id] & set(selection.unplaced)))
        selection.unplaced[run_id] = Unplaced(
            run_id, UnplacedReason.WAITS_FOR_UNPLACED, waits_for=waits_for
        )

    # What had too little filament beside a run that now stays out may fit after all.
    short_before = _short_on_filament(prepared, selection, planned | candidates)

    if is_undecided or not candidates:
        selection.run_ids |= candidates
        return _with_run_levels(needed, selection)

    allowed_late = needed.best.score.late if needed.best else 0
    late_is_proven = needed.best is None or Level.SOFT_DEADLINES in needed.proven

    def least_late(run_ids: set[str], budget: Meter) -> tuple[int | None, bool]:
        if place_blockers(prepared, run_ids):
            return None, True

        printer = _only_printer(prepared, run_ids)

        if printer is not None:
            return OnePrinter(prepared, printer, run_ids, budget).least_late()

        best = spread_over_printers(prepared, run_ids, budget).best

        return (None if best is None else best.score.late), False

    choice = most_optional_runs(
        prepared,
        planned,
        candidates | short_before,
        allowed_late,
        least_late,
        meter.aside(max(_LEAST_STEPS, meter.max_steps // 2)),
    )
    chosen = needed

    if choice.run_ids:
        chosen = _attempt(prepared, planned | choice.run_ids, meter)

        # The full search looks at more than the lateness, so it can miss what the short one saw.
        if chosen.best is None or chosen.best.score.late > allowed_late:
            choice = replace(choice, run_ids=frozenset(), proven=False)
            chosen = needed

    selection.take_back(short_before & choice.run_ids)

    for run_id in sorted(candidates - choice.run_ids):
        selection.unplaced[run_id] = Unplaced(run_id, UnplacedReason.OPTIONAL_NO_TIME)

    selection.run_ids |= choice.run_ids

    if late_is_proven:
        chosen = replace(chosen, proven=chosen.proven | {Level.SOFT_DEADLINES})

    return _with_run_levels(chosen, selection, optional_is_proven=choice.proven and late_is_proven)


def _short_on_filament(
    prepared: Prepared, selection: Selection, planned: set[str]
) -> frozenset[str]:
    """Optional runs that only lack filament, or only wait for such a run."""
    lacks_filament = {
        run_id
        for blocker in selection.blockers
        if blocker.kind in {BlockerKind.SPOOL_CAPACITY, BlockerKind.SPOOL_IN_USE}
        for run_id in blocker.run_ids
    }
    waits = {
        run_id
        for run_id, unplaced in selection.unplaced.items()
        if unplaced.reason is UnplacedReason.WAITS_FOR_UNPLACED
    }
    possible = (lacks_filament | waits) - prepared.needed

    return frozenset(
        run_id
        for run_id in possible
        if prepared.with_all_before(run_id) & set(prepared.runs) <= planned | possible
    )


def _with_run_levels(
    schedule: Schedule, selection: Selection, *, optional_is_proven: bool = True
) -> Schedule:
    """Each level is only proven when the levels above it are."""
    if schedule.best is None:
        return schedule

    stopped_by_a_rule = any(blocker.blocks_everything for blocker in selection.blockers)
    proven = set(schedule.proven)

    if selection.most_is_proven and not stopped_by_a_rule:
        proven.add(Level.NEEDED_PLANNED)
    else:
        proven.clear()

    if optional_is_proven and Level.SOFT_DEADLINES in proven:
        proven.add(Level.OPTIONAL_PLANNED)
    else:
        proven &= {Level.NEEDED_PLANNED, Level.SOFT_DEADLINES}

    return replace(schedule, proven=frozenset(proven))


# --- A fixed set of runs -------------------------------------------------------------------------


def _attempt(prepared: Prepared, run_ids: Collection[str], meter: Meter) -> Schedule:
    printer = _only_printer(prepared, run_ids)

    if printer is None:
        return spread_over_printers(prepared, run_ids, meter)

    return OnePrinter(prepared, printer, run_ids, meter).solve()


def _schedule_or_block(prepared: Prepared, selection: Selection, meter: Meter) -> Schedule:
    while True:
        if not selection.run_ids and not prepared.problem.active:
            return Schedule(None)

        found = place_blockers(prepared, selection.run_ids)

        if found:
            _block(prepared, selection, found)
            continue

        printer = _only_printer(prepared, selection.run_ids)

        if printer is None:
            found = certain_blockers(prepared, selection.run_ids, meter)

            if not found:
                schedule = spread_over_printers(prepared, selection.run_ids, meter)
                return _with_honest_reason(prepared, schedule)
        else:
            schedule = OnePrinter(prepared, printer, selection.run_ids, meter).solve()

            if not schedule.impossible:
                return schedule

            if not prepared.horizon_is_enough:
                return _with_honest_reason(prepared, schedule)

            found = time_blockers(prepared, printer, selection.run_ids, meter)

        if not _block(prepared, selection, found):
            # It is about the running print alone: leaving out more runs changes nothing.
            return Schedule(None, impossible=True)


def _with_honest_reason(prepared: Prepared, schedule: Schedule) -> Schedule:
    """Finding nothing before the end of a calendar that is too short proves nothing."""
    if schedule.best is not None or prepared.horizon_is_enough:
        return schedule

    return Schedule(None, why_none=UnplacedReason.BEYOND_HORIZON)


def _block(prepared: Prepared, selection: Selection, found: list[Blocker]) -> bool:
    """Whether this leaves fewer runs to plan."""
    before = len(selection.run_ids)
    named = {blocker.deadline_id for blocker in selection.blockers}

    for blocker in found:
        if blocker.deadline_id is None or blocker.deadline_id not in named:
            selection.block(prepared, blocker)

    return len(selection.run_ids) < before


def _only_printer(prepared: Prepared, run_ids: Collection[str]) -> Printer | None:
    """The printer to plan when no other one plays a part."""
    in_use = {active.printer_id for active in prepared.problem.active}

    for run_id in run_ids:
        in_use |= {printer.id for printer in prepared.printers_for(prepared.runs[run_id])}

    involved = [printer for printer in prepared.printers if printer.id in in_use]

    return involved[0] if len(involved) == 1 else None
