"""How far ahead the plan has to look.

"Impossible" is only true when a longer calendar would not help. So the calendar reaches past a
plain plan that prints everything one by one, and well beyond it: enough to see every weekly
window a few times more.
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from filamentry.planner.engine.calendar import Calendar, to_seconds
from filamentry.planner.engine.run_rules import (
    in_waiting_order,
    no_running_at_night,
    no_swaps_at_night,
    used_channels,
)
from filamentry.planner.engine.types import GateState, PlanningProblem, Run

_DAY_S = 86_400
# Three weeks without a moment for a run, outside the owner's exceptions: there never is one.
_WHOLE_PATTERN_DAYS = 21
_LONGEST_HORIZON_DAYS = 1_100


def build_calendar(problem: PlanningProblem) -> Calendar:
    """The calendar grows until everything fits, or until the longest horizon."""
    zone = ZoneInfo(problem.hours.timezone)
    first_day = problem.as_of.astimezone(zone).date() - timedelta(days=1)

    days_ahead = (_last_fixed_moment(problem) - to_seconds(problem.as_of)) // _DAY_S + 2
    day_count = min(days_ahead + _WHOLE_PATTERN_DAYS, _LONGEST_HORIZON_DAYS)

    while True:
        calendar = Calendar(problem.hours, first_day, day_count)

        if day_count == _LONGEST_HORIZON_DAYS or reaches_far_enough(problem, calendar):
            return calendar

        day_count = min(day_count * 3 // 2, _LONGEST_HORIZON_DAYS)


def reaches_far_enough(problem: PlanningProblem, calendar: Calendar) -> bool:
    """Whether a plan that exists at all also exists before the end of this calendar.

    Whatever a plan does before the last fixed moment, the runs that are left can follow one by
    one after it. Runs that never find a moment are skipped here: screening names them.
    """
    ready = _last_fixed_moment(problem)
    runs = {run.id: run for run in problem.runs}
    waiting: list[Run | None] = [None] * len(problem.active)
    # The checker also gets problems that contradict themselves; any order will do for those.
    in_order, in_a_circle = in_waiting_order(problem)
    waiting += [runs[run_id] for run_id in [*in_order, *in_a_circle]]

    for run in waiting:
        off_the_bed = _off_the_bed(problem, calendar, run, ready)

        if off_the_bed is not None:
            ready = off_the_bed
        elif not _saw_the_whole_pattern(problem, calendar, ready):
            return False

    return calendar.horizon_end >= ready + _WHOLE_PATTERN_DAYS * _DAY_S


def _last_fixed_moment(problem: PlanningProblem) -> int:
    moments = [problem.as_of]
    moments += [pin.start_at for pin in problem.start_pins]
    moments += [run.finish_at for run in problem.active if run.finish_at is not None]
    moments += [deadline.at for deadline in problem.deadlines if deadline.hard]

    return max(to_seconds(moment) for moment in moments)


def _saw_the_whole_pattern(problem: PlanningProblem, calendar: Calendar, ready: int) -> bool:
    regular_from = ready

    for exception in problem.hours.exceptions:
        day_after = datetime.combine(exception.day, datetime.min.time(), UTC) + timedelta(days=2)
        regular_from = max(regular_from, to_seconds(day_after))

    return calendar.horizon_end >= regular_from + _WHOLE_PATTERN_DAYS * _DAY_S


def _off_the_bed(
    problem: PlanningProblem, calendar: Calendar, run: Run | None, ready: int
) -> int | None:
    """When this run is removed if it is the next one after ``ready``. None is the active run."""
    allowances = problem.allowances
    hours = calendar.attended_hours(no_overnight_swaps=no_swaps_at_night(problem, run))
    finish = ready

    if run is not None:
        for gate in problem.gates:
            waits = gate.state is GateState.PENDING and run.id in gate.dependents

            if not waits or not gate.review_s:
                continue

            review = calendar.attended.fit(ready, gate.review_s)

            if review is None:
                return None

            ready = review.end

        start = _start(problem, calendar, run, ready)

        if start is None:
            return None

        finish = start + (run.duration_s or 0)

    removal = hours.fit(finish + allowances.cooling_s, allowances.handling_s)

    return None if removal is None else removal.end


def _start(problem: PlanningProblem, calendar: Calendar, run: Run, ready: int) -> int | None:
    """With every spool still to load and by day if wanted; otherwise as soon as it can go."""
    hours = calendar.attended_hours(no_overnight_swaps=no_swaps_at_night(problem, run))
    slots = max((printer.channel_count for printer in problem.printers), default=1)
    switches = run.allow_spool_switch or any(need.allow_spool_switch for need in run.channels)
    most_loads = slots if switches else used_channels(run)
    lead = most_loads * problem.allowances.loading_s
    by_day = problem.rules.prefer_daytime_finish

    for loading, daytime in ((lead, by_day), (lead, False), (0, False)):
        start = calendar.first_start(
            hours,
            ready=ready,
            lead=loading,
            duration=run.duration_s or 0,
            awake=no_running_at_night(problem, run),
            by_day=daytime,
        )

        if start is not None:
            return start

    return None
