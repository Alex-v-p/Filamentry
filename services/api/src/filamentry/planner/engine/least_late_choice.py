"""The plan when an optional run can help the needed ones: by filling a place before a pinned one,
or by taking a print off the bed earlier."""

from dataclasses import replace

from filamentry.planner.engine.fixed_runs import (
    attempt,
    block,
    least_late_of,
    only_printer,
    schedule_or_blockers,
)
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.one_printer import Schedule
from filamentry.planner.engine.optional_runs import (
    Lateness,
    OptionalRuns,
    budget_for_choices,
    least_late_runs,
)
from filamentry.planner.engine.place_limits import place_blockers
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.selection import Selection
from filamentry.planner.engine.settling import settle, short_on_filament, with_run_levels
from filamentry.planner.engine.time_limits import time_blockers
from filamentry.planner.engine.types import Blocker, Level

_NOTHING_ADDED = OptionalRuns(frozenset(), None, proven=False)


def least_late_choice(
    prepared: Prepared, selection: Selection, together: Schedule | None, meter: Meter
) -> Schedule:
    """The needed runs as early as any choice of optional runs allows, then the most of those.

    A needed run is only blocked when no choice works. Without it the question starts again.
    ``together`` is the schedule of all runs, when their places can hold.
    """
    budget = budget_for_choices(meter)

    while True:
        optional = selection.run_ids - prepared.needed
        planned = selection.run_ids - optional
        short_before = short_on_filament(prepared, selection, selection.run_ids)

        choice = least_late_runs(
            prepared,
            planned,
            optional | short_before,
            least_late_of(prepared),
            budget,
            {} if together is None else {frozenset(optional): _lateness(together)},
        )

        if choice.late is not None:
            choice, schedule = _schedule_choice(
                prepared, planned, choice, frozenset(optional), together, meter
            )
            choice, schedule = _unless_later_than_alone(prepared, planned, choice, schedule, meter)

            if schedule is not None:
                settle(selection, optional, short_before, choice)
                return _with_choice_levels(schedule, selection, choice)

        outcome = schedule_or_blockers(prepared, planned, meter)

        if isinstance(outcome, Schedule):
            is_undecided = outcome.best is None and bool(planned) and not outcome.impossible

            if not is_undecided:
                settle(selection, optional, short_before, _NOTHING_ADDED)

            return _with_choice_levels(outcome, selection, _NOTHING_ADDED)

        found = _blockers_beside(prepared, planned, optional, meter) or outcome

        if not block(prepared, selection, found):
            # It is about the running print alone: leaving out more runs changes nothing.
            settle(selection, optional, short_before, _NOTHING_ADDED)
            return Schedule(None, impossible=True)

        together = None


def _lateness(schedule: Schedule) -> Lateness:
    if schedule.best is None:
        return Lateness(None, schedule.impossible)

    return Lateness(schedule.best.score.late, Level.SOFT_DEADLINES in schedule.proven)


def _schedule_choice(
    prepared: Prepared,
    planned: set[str],
    choice: OptionalRuns,
    optional: frozenset[str],
    together: Schedule | None,
    meter: Meter,
) -> tuple[OptionalRuns, Schedule | None]:
    """The chosen runs with all their details. The plan with everything is there to fall back on."""
    run_ids = planned | choice.run_ids

    if not run_ids and not prepared.problem.active:
        return choice, Schedule(None)

    late_together = None if together is None else _lateness(together).seconds

    if late_together is not None and choice.run_ids == optional:
        return choice, together

    schedule = attempt(prepared, run_ids, meter)
    late = _lateness(schedule).seconds

    if late is not None and late == choice.late:
        return choice, schedule

    # The full search looks at more than the lateness, so it can miss what the short one saw.
    if late_together is not None and (late is None or late_together <= late):
        return OptionalRuns(optional, late_together, proven=False), together

    if late is None:
        return choice, None

    return OptionalRuns(choice.run_ids, late, proven=False), schedule


def _unless_later_than_alone(
    prepared: Prepared,
    planned: set[str],
    choice: OptionalRuns,
    schedule: Schedule | None,
    meter: Meter,
) -> tuple[OptionalRuns, Schedule | None]:
    """The needed runs alone instead, when a full search for those is less late.

    On a large plan the short searches only give a rough figure per choice, so a choice with
    optional runs can win while it makes the needed ones later. The search here has a budget of
    its own, also when no optional run was chosen: the others may have left too little to it.
    """
    late = None if schedule is None else _lateness(schedule).seconds

    if choice.proven or not late or place_blockers(prepared, planned):
        return choice, schedule

    alone = attempt(prepared, planned, meter.aside(meter.max_steps))
    late_alone = _lateness(alone).seconds

    if late_alone is None or late_alone >= late:
        return choice, schedule

    return OptionalRuns(frozenset(), late_alone, proven=False), alone


def _with_choice_levels(schedule: Schedule, selection: Selection, choice: OptionalRuns) -> Schedule:
    """What is proven for these runs says nothing about another choice that could be less late."""
    proven = schedule.proven - {Level.SOFT_DEADLINES}

    if choice.proven or choice.late == 0:
        proven |= {Level.SOFT_DEADLINES}

    return with_run_levels(
        replace(schedule, proven=proven), selection, optional_is_proven=choice.proven
    )


def _blockers_beside(
    prepared: Prepared, planned: set[str], optional: set[str], meter: Meter
) -> list[Blocker]:
    """What stops the needed runs when their pinned places do hold beside the optional ones.

    Judged alone they would blame a pin for a place that an optional run can fill.
    """
    everything = planned | optional

    if not place_blockers(prepared, planned) or place_blockers(prepared, everything):
        return []

    printer = only_printer(prepared, everything)

    if printer is None or not prepared.horizon_is_enough:
        return []

    found = time_blockers(prepared, printer, everything, meter)

    return [blocker for blocker in found if set(blocker.run_ids) & planned]
