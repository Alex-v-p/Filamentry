"""From the runs that can be planned to a schedule, or to what is in the way.

Everything is tried together first. Only when that is late or impossible does it matter which
runs are optional. Normally an extra run only takes time: then the needed ones are planned alone,
and ``optional_runs`` adds as many of the others as leave the needed ones where they are. When an
extra run can also help, ``least_late_choice`` judges the needed ones beside the optional runs.
"""

from dataclasses import replace

from filamentry.planner.engine.fixed_runs import attempt, least_late_of, schedule_or_block
from filamentry.planner.engine.least_late_choice import least_late_choice
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.one_printer import Schedule
from filamentry.planner.engine.optional_runs import (
    another_run_can_help,
    budget_for_choices,
    most_optional_runs,
)
from filamentry.planner.engine.place_limits import place_blockers
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.selection import Selection
from filamentry.planner.engine.settling import settle, short_on_filament, with_run_levels
from filamentry.planner.engine.types import Level, Unplaced, UnplacedReason


def schedule_runs(prepared: Prepared, selection: Selection, meter: Meter) -> Schedule:
    """The best schedule for the selected runs. Runs that a must rule makes impossible drop out."""
    optional = selection.run_ids - prepared.needed

    if not optional:
        return with_run_levels(schedule_or_block(prepared, selection, meter), selection)

    together: Schedule | None = None

    if not place_blockers(prepared, selection.run_ids):
        together = attempt(prepared, selection.run_ids, meter)

        # Nothing is late, so nothing can be less late without the optional runs.
        if together.best is not None and together.best.score.late == 0:
            return with_run_levels(together, selection)

    if another_run_can_help(prepared):
        return least_late_choice(prepared, selection, together, meter)

    selection.run_ids -= optional
    needed = schedule_or_block(prepared, selection, meter)

    # A timeout can leave no replacement or one that merely ties. With nothing
    # required or running, an empty schedule is on time, so try optional subsets.
    if (
        together is not None
        and together.best is not None
        and (selection.run_ids or prepared.problem.active)
        and (needed.best is None or needed.best.score.late >= together.best.score.late)
    ):
        selection.run_ids |= optional
        if Level.SOFT_DEADLINES not in needed.proven:
            together = replace(together, proven=frozenset())
        return with_run_levels(together, selection)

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
    short_before = short_on_filament(prepared, selection, planned | candidates)

    if is_undecided or not candidates:
        selection.run_ids |= candidates
        return with_run_levels(needed, selection)

    allowed_late = needed.best.score.late if needed.best else 0
    late_is_proven = needed.best is None or Level.SOFT_DEADLINES in needed.proven

    choice = most_optional_runs(
        prepared,
        planned,
        candidates | short_before,
        allowed_late,
        least_late_of(prepared),
        budget_for_choices(meter),
    )
    chosen = needed

    if choice.run_ids:
        chosen = attempt(prepared, planned | choice.run_ids, meter)

        # The full search looks at more than the lateness, so it can miss what the short one saw.
        if chosen.best is None or chosen.best.score.late > allowed_late:
            choice = replace(choice, run_ids=frozenset(), proven=False)
            chosen = needed

    settle(selection, candidates, short_before, choice)

    if late_is_proven:
        chosen = replace(chosen, proven=chosen.proven | {Level.SOFT_DEADLINES})

    return with_run_levels(chosen, selection, optional_is_proven=choice.proven and late_is_proven)
