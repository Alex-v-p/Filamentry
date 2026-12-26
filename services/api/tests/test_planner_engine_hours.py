"""Lines of hours that touch count as one, because the owner is there the whole time (D5)."""

from collections.abc import Sequence
from dataclasses import replace
from datetime import date

import pytest

from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.oracle import enumerate_best
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    ActiveRun,
    Allowances,
    DayException,
    DayKind,
    OperatorHours,
    PlanningProblem,
    SleepHours,
    WeeklyWindow,
)

from .test_planner_engine_support import local, local_text, simple_run, small, span

type Line = tuple[int, str, str]

THURSDAY = 3
FRIDAY = 4
# Midnight as an end is 00:00: an end at or before the start is on the next day.
AROUND_MIDNIGHT: Sequence[Line] = [(THURSDAY, "20:00", "00:00"), (FRIDAY, "00:00", "02:00")]


def hours_of(lines: Sequence[Line], **changes: object) -> OperatorHours:
    hours = OperatorHours(
        timezone="Europe/Brussels",
        weekly=tuple(WeeklyWindow(day, span(start, end)) for day, start, end in lines),
        sleep=SleepHours(span("03:00", "07:00")),
    )

    return replace(hours, **changes)  # type: ignore[arg-type]


def one_swap(hours: OperatorHours, print_ends: str) -> PlanningProblem:
    """Thursday 15 January: a print is running, and one plate follows it. A swap is 15 min."""
    return small(
        simple_run("next", 3600),
        as_of=local("2026-01-15 18:30"),
        hours=hours,
        active=(ActiveRun("now", "cc2", local(print_ends)),),
        allowances=Allowances(handling_s=900, swap_before_every_start=True),
    )


def swap_of(problem: PlanningProblem) -> tuple[str | None, str | None]:
    result = plan(problem, with_proposals=False)
    answer = enumerate_best(problem)
    [taken_off] = result.removals
    [following] = result.planned

    assert check_plan(problem, result) == ()
    assert answer is not None
    assert result.totals.last_print_finish_at is not None
    assert int(result.totals.last_print_finish_at.timestamp()) == answer.finish

    return local_text(taken_off.start_at), local_text(following.start_at)


@pytest.mark.parametrize(
    ("second_line_from", "swap"),
    [
        ("20:00", ("Thu 15 Jan 19:55:00", "Thu 15 Jan 20:10:00")),
        # A minute between them: the swap waits for the second line.
        ("20:01", ("Thu 15 Jan 20:01:00", "Thu 15 Jan 20:16:00")),
    ],
)
def test_a_swap_may_cross_from_one_line_into_the_next(
    second_line_from: str, swap: tuple[str, str]
) -> None:
    lines = [(THURSDAY, "18:00", "20:00"), (THURSDAY, second_line_from, "23:00")]

    assert swap_of(one_swap(hours_of(lines), "2026-01-15 19:55")) == swap


def test_lines_that_touch_at_midnight_are_one() -> None:
    problem = one_swap(hours_of(AROUND_MIDNIGHT), "2026-01-15 23:55")

    assert swap_of(problem) == ("Thu 15 Jan 23:55:00", "Fri 16 Jan 00:10:00")


def test_a_day_away_cuts_the_lines_at_midnight() -> None:
    away = DayException(date(2026, 1, 16), DayKind.AWAY)
    problem = one_swap(hours_of(AROUND_MIDNIGHT, exceptions=(away,)), "2026-01-15 23:55")

    # The next hours are those of a week later.
    assert swap_of(problem) == ("Thu 22 Jan 20:00:00", "Thu 22 Jan 20:15:00")
