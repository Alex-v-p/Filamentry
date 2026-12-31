"""Loading takes attended time: what that makes impossible, and what it only puts off."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.reserve import channel_need
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    Allowances,
    BlockerKind,
    DayException,
    DayKind,
    PlanStatus,
    Rules,
    WeeklyWindow,
)

from .test_planner_engine_support import (
    DEMO_HOURS,
    local_text,
    planned_ids,
    simple_run,
    small,
    span,
    spool,
)

HOUR = 3600
MINUTE = 60


def test_a_plate_waits_for_the_one_day_with_time_to_load_it() -> None:
    """Three spools take 45 minutes. Every day has half an hour, except one far ahead."""
    colours = ("Black", "White", "Red")
    needs = tuple(
        channel_need(number, "PETG", colour, Decimal(10))
        for number, colour in enumerate(colours, start=1)
    )
    half_hours = tuple(WeeklyWindow(day, span("18:00", "18:30")) for day in range(7))
    day_at_home = DayException(date(2026, 3, 20), DayKind.HOME)
    problem = small(
        replace(simple_run("three", HOUR), channels=needs),
        spools=tuple(spool(colour, colour, "500") for colour in colours),
        hours=replace(DEMO_HOURS, weekly=half_hours, exceptions=(day_at_home,)),
        allowances=Allowances(handling_s=15 * MINUTE, loading_s=15 * MINUTE),
    )
    result = plan(problem)

    assert result.status is PlanStatus.OPTIMAL
    assert local_text(result.planned[0].start_at) == "Fri 20 Mar 07:45:00"
    assert check_plan(problem, result) == ()


def test_loading_shortens_the_longest_print_between_two_nights() -> None:
    """From 07:00 to 23:00 is 16 hours, but the spool goes in first."""
    problem = small(
        simple_run("long", 15 * HOUR + 55 * MINUTE),
        simple_run("short", HOUR, colour="White"),
        spools=(spool("one", "Black", "500"), spool("two", "White", "500")),
        allowances=Allowances(loading_s=10 * MINUTE),
        rules=Rules(no_overnight_running=True),
    )
    result = plan(problem)
    [blocker] = result.blockers

    assert (blocker.kind, blocker.run_ids) == (BlockerKind.NO_OVERNIGHT_RUNNING, ("long",))
    assert blocker.needed_s == 15 * HOUR + 55 * MINUTE
    assert blocker.available_s == 15 * HOUR + 50 * MINUTE
    assert planned_ids(result) == {"short"}
