"""The times of prints whose order is fixed, by the engine's calendar and swap rule.

No solver, no database and no clock: every second here is counted from the epoch.
"""

from collections.abc import Hashable, Sequence
from dataclasses import dataclass, replace

from filamentry.planner.engine.calendar import Calendar

# The latest arrival is rounded down to this (D5, "How late can I be").
ARRIVAL_STEP_S = 5 * 60


@dataclass(frozen=True)
class NextPrint:
    key: Hashable
    # None: nobody knows how long it takes, or when it can start. It then has no times, and the
    # others go on without it.
    duration_s: int | None
    not_before: int = 0
    # No part of it may lie in the sleep hours.
    is_awake: bool = False


@dataclass(frozen=True)
class TimedPrint:
    key: Hashable
    swap_from: int
    start: int
    end: int
    window: int


@dataclass(frozen=True)
class Visit:
    """One line of swap hours with everything that is done in it."""

    window: int
    first_action: int
    last_action: int
    takes_off: tuple[Hashable, ...]
    starts: tuple[Hashable, ...]


@dataclass(frozen=True)
class Schedule:
    prints: tuple[TimedPrint, ...]
    visits: tuple[Visit, ...]
    # Of the last print. None: nothing is to be printed or taken off.
    end: int | None
    off_bed: int | None


@dataclass(frozen=True)
class Bed:
    """The printer from where the times begin."""

    # When it is free: now, or the end of what prints.
    free_from: int
    # What lies on it until the first swap. None: nothing, or a print that isn't in the plan.
    holds: Hashable | None = None
    is_empty: bool = True


def first_start(calendar: Calendar, one: NextPrint, ready: int, swap_s: int) -> int | None:
    """When this print can start on a bed that is free from ``ready``, by the rules it was planned
    with. None: beyond the days that are looked at, or nobody knows how long it takes."""
    if one.duration_s is None:
        return None

    return calendar.first_start(
        calendar.attended,
        ready=ready,
        lead=swap_s,
        duration=one.duration_s,
        not_before=one.not_before,
        awake=one.is_awake,
    )


def make_schedule(
    calendar: Calendar, bed: Bed, queue: Sequence[NextPrint], swap_s: int
) -> Schedule:
    prints: list[TimedPrint] = []
    ready = bed.free_from

    for one in queue:
        if one.duration_s is None:
            continue

        start = first_start(calendar, one, ready, swap_s)
        window = None if start is None else calendar.window_at(start)

        # Beyond the days that are looked at.
        if start is None or window is None:
            break

        prints.append(TimedPrint(one.key, start - swap_s, start, start + one.duration_s, window))
        ready = start + one.duration_s

    return _with_visits(calendar, bed, prints, swap_s)


def _with_visits(
    calendar: Calendar, bed: Bed, prints: Sequence[TimedPrint], swap_s: int
) -> Schedule:
    steps: list[Visit] = []
    on_bed = () if bed.is_empty or bed.holds is None else (bed.holds,)

    for one in prints:
        steps.append(Visit(one.window, one.swap_from, one.start, on_bed, (one.key,)))
        on_bed = (one.key,)

    is_empty = bed.is_empty and not prints
    end = prints[-1].end if prints else None if bed.is_empty else bed.free_from
    last = None if is_empty or end is None else calendar.attended.fit(end, swap_s)

    if last is not None:
        steps.append(Visit(last.window, last.begin, last.end, on_bed, ()))

    return Schedule(
        prints=tuple(prints),
        visits=_joined(steps),
        end=end,
        off_bed=None if last is None else last.begin,
    )


def _joined(steps: Sequence[Visit]) -> tuple[Visit, ...]:
    """What is done in the same line of hours is one visit."""
    visits: list[Visit] = []

    for step in steps:
        if visits and visits[-1].window == step.window:
            visits[-1] = replace(
                visits[-1],
                last_action=step.last_action,
                takes_off=(*visits[-1].takes_off, *step.takes_off),
                starts=(*visits[-1].starts, *step.starts),
            )
        else:
            visits.append(step)

    return tuple(visits)


def latest_arrival(
    calendar: Calendar, bed: Bed, queue: Sequence[NextPrint], swap_s: int
) -> int | None:
    """The latest arrival that moves neither the next visit nor the end, on whole 5 minutes.

    None: less than 5 minutes later already moves something, or nothing has to be started.
    """
    planned = make_schedule(calendar, bed, queue, swap_s)

    if not planned.visits or not planned.visits[0].starts:
        return None

    first = planned.visits[0]
    window = calendar.windows[first.window]
    # Whole steps, of which the first is at least 5 minutes later than planned.
    lowest = -(-(first.first_action + ARRIVAL_STEP_S) // ARRIVAL_STEP_S)
    highest = (window.end - swap_s) // ARRIVAL_STEP_S
    found: int | None = None

    # A later arrival never makes anything earlier, so the last one that changes nothing is found
    # by halving.
    while lowest <= highest:
        middle = (lowest + highest) // 2
        arrival = middle * ARRIVAL_STEP_S
        late = make_schedule(
            calendar, replace(bed, free_from=max(bed.free_from, arrival)), queue, swap_s
        )

        if _is_the_same(planned, late):
            found = arrival
            lowest = middle + 1
        else:
            highest = middle - 1

    return found


def _is_the_same(planned: Schedule, late: Schedule) -> bool:
    if len(planned.visits) != len(late.visits) or planned.end != late.end:
        return False

    if planned.visits[0].starts != late.visits[0].starts:
        return False

    return all(
        (one.window, one.first_action, one.starts)
        == (other.window, other.first_action, other.starts)
        for one, other in zip(planned.visits[1:2], late.visits[1:2], strict=True)
    )
