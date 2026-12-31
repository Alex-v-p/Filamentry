"""Impossible is only said with proof: few windows, too much to load, several printers."""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal

import pytest

from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.reserve import channel_need
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    ActiveRun,
    Allowances,
    BlockerKind,
    Budget,
    DayException,
    DayKind,
    Deadline,
    FitGate,
    InvalidProblemError,
    OperatorHours,
    PlanningProblem,
    PlanStatus,
    Printer,
    ProposalKind,
    Rules,
    StartPin,
    TimeSpan,
    UnplacedReason,
    WeeklyWindow,
)

from .test_planner_engine_support import (
    CC2,
    DEMO_HOURS,
    MONDAY_EVENING,
    enclosure,
    local,
    local_text,
    outcome_of,
    planned_ids,
    simple_run,
    small,
    span,
    spool,
)

HOUR = 3600
TWO_PRINTERS = (CC2, Printer("second", "Second", 4))


def once_a_week(weekday: int, window: TimeSpan) -> OperatorHours:
    return replace(DEMO_HOURS, weekly=(WeeklyWindow(weekday, window),))


SUNDAY_EVENING = once_a_week(6, span("18:00", "20:00"))
SATURDAY = once_a_week(5, span("09:00", "23:00"))

# --- Few windows ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("hours", "count", "run_hours"),
    [(SUNDAY_EVENING, 6, 12), (SATURDAY, 8, 14), (SUNDAY_EVENING, 30, 12)],
    ids=["sunday", "saturday", "half-a-year"],
)
def test_one_window_a_week_takes_weeks_but_is_possible(
    hours: OperatorHours, count: int, run_hours: int
) -> None:
    runs = [simple_run(f"{number:02}", run_hours * HOUR) for number in range(count)]
    problem = small(*runs, hours=hours)
    result = plan(problem)

    assert result.status in {PlanStatus.OPTIMAL, PlanStatus.FEASIBLE}
    assert len(result.planned) == count
    assert check_plan(problem, result) == ()


def test_a_long_absence_is_waited_for() -> None:
    first = date(2026, 1, 12)
    away = tuple(DayException(first + timedelta(days=n), DayKind.AWAY) for n in range(120))
    result = plan(small(simple_run("a", HOUR), hours=replace(DEMO_HOURS, exceptions=away)))

    assert result.status is PlanStatus.OPTIMAL
    assert local_text(result.planned[0].start_at) == "Tue 12 May 07:00:00"


def test_beyond_the_longest_horizon_nothing_is_proven() -> None:
    """Every run needs a week of its own, and the calendar ends after three years."""
    runs = [simple_run(f"{number:03}", 12 * HOUR, grams="1") for number in range(170)]
    problem = small(
        *runs,
        hours=SUNDAY_EVENING,
        budget=Budget(max_steps=2_000),
        spools=(spool("one", "Black", "5000"),),
    )
    result = plan(problem)

    assert result.status is PlanStatus.TIMED_OUT
    assert result.blockers == ()
    assert {item.reason for item in result.unplaced} == {UnplacedReason.BEYOND_HORIZON}


# --- Too much to load ----------------------------------------------------------------------------

COLOURS = ("Black", "White", "Red", "Blue")


def loading_problem(minutes: int, ordinary_colour: str) -> PlanningProblem:
    """One plate in four colours, two ordinary ones, and 15 minutes to load each spool."""
    needs = tuple(
        channel_need(number, "PETG", colour, Decimal(10))
        for number, colour in enumerate(COLOURS, start=1)
    )
    daily = tuple(WeeklyWindow(day, span("18:00", f"18:{minutes}")) for day in range(7))

    return small(
        replace(simple_run("four", HOUR), channels=needs),
        simple_run("one", HOUR, colour=ordinary_colour),
        simple_run("two", HOUR, colour=ordinary_colour),
        spools=tuple(spool(colour, colour, "500") for colour in (*COLOURS, "Green")),
        hours=replace(DEMO_HOURS, weekly=daily),
        allowances=Allowances(handling_s=900, loading_s=900),
    )


def test_a_plate_that_takes_too_long_to_load_leaves_the_others_alone() -> None:
    result = plan(loading_problem(45, "Green"))
    [blocker] = result.blockers

    assert result.status is PlanStatus.INFEASIBLE
    assert (blocker.kind, blocker.run_ids) == (BlockerKind.OPERATOR_WINDOWS, ("four",))
    assert (blocker.needed_s, blocker.available_s) == (3600, 2700)
    assert planned_ids(result) == {"one", "two"}


def test_a_spool_that_another_run_leaves_behind_is_not_loaded_again() -> None:
    result = plan(loading_problem(45, "Black"))

    assert result.status is PlanStatus.OPTIMAL
    assert result.blockers == ()


def test_runs_that_only_fail_together_leave_out_as_few_as_possible() -> None:
    """One four-colour plate could find its spools loaded by the other. Only the search shows that
    neither of them can go first."""
    problem = loading_problem(45, "Green")
    four = problem.runs[0]
    twin = replace(four, id="four-again")
    result = plan(replace(problem, runs=(*problem.runs, twin)))
    blocked = {run_id for blocker in result.blockers for run_id in blocker.run_ids}

    assert result.status is PlanStatus.INFEASIBLE
    assert blocked == {"four", "four-again"}
    assert {(item.needed_s, item.available_s) for item in result.blockers} == {(3600, 2700)}
    assert planned_ids(result) == {"one", "two"}


def test_a_review_that_fits_no_window_blocks_what_waits_for_it() -> None:
    gate = FitGate("fit", "Fit", ("a",), ("b",), review_s=3 * HOUR)
    problem = small(
        simple_run("a", HOUR), simple_run("b", HOUR), gates=(gate,), hours=SUNDAY_EVENING
    )
    result = plan(problem)
    [blocker] = result.blockers

    assert (blocker.kind, blocker.run_ids) == (BlockerKind.OPERATOR_WINDOWS, ("b",))
    assert (blocker.needed_s, blocker.available_s) == (3 * HOUR, 2 * HOUR)
    assert planned_ids(result) == {"a"}


# --- Several printers ----------------------------------------------------------------------------


def test_a_deadline_no_printer_can_meet_is_named() -> None:
    due = Deadline("party", "Party", ("a",), MONDAY_EVENING + timedelta(hours=5), hard=True)
    runs = (simple_run("a", 20 * HOUR), simple_run("b", HOUR))
    result = plan(small(*runs, printers=TWO_PRINTERS, deadlines=(due,)))
    [blocker] = result.blockers

    assert result.status is PlanStatus.INFEASIBLE
    assert (blocker.kind, blocker.deadline_id) == (BlockerKind.HARD_DEADLINE, "party")
    assert blocker.run_ids == ("a",)
    assert local_text(blocker.earliest_at) == "Tue 13 Jan 18:15:00"
    assert not blocker.earliest_is_proven
    assert planned_ids(result) == {"b"}

    [move] = [item for item in result.proposals if item.kind is ProposalKind.MOVE_DEADLINE]
    assert outcome_of(move).unplaced_run_ids == ()


def test_a_start_before_every_printer_is_free_is_named() -> None:
    active = tuple(
        ActiveRun(f"on-{printer.id}", printer.id, local("2026-01-13 07:00"))
        for printer in TWO_PRINTERS
    )
    pin = StartPin("a", local("2026-01-12 19:00"))
    result = plan(
        small(simple_run("a", HOUR), printers=TWO_PRINTERS, active=active, start_pins=(pin,))
    )

    assert [blocker.kind for blocker in result.blockers] == [BlockerKind.START_PIN]


def test_not_finding_a_plan_is_not_called_a_lack_of_time() -> None:
    """Three runs, each possible on its own, and only two printers before the deadline."""
    due = Deadline("due", "Due", ("a", "b", "c"), local("2026-01-12 22:30"), hard=True)
    runs = [simple_run(name, 4 * HOUR) for name in "abc"]
    spools = tuple(spool(name, "Black", "100") for name in "abc")
    result = plan(small(*runs, printers=TWO_PRINTERS, spools=spools, deadlines=(due,)))

    assert result.status is PlanStatus.TIMED_OUT
    assert not result.budget_exhausted
    assert {item.reason for item in result.unplaced} == {UnplacedReason.NOT_FOUND}


# --- What is said about nights and deadlines -----------------------------------------------------


@pytest.mark.parametrize(
    "rules",
    [
        Rules(no_overnight_running=True),
        Rules(no_overnight_swaps=True),
        Rules(prefer_daytime_finish=True),
    ],
)
def test_a_rule_about_the_night_needs_sleep_hours(rules: Rules) -> None:
    hours = replace(DEMO_HOURS, sleep=None)

    with pytest.raises(InvalidProblemError):
        plan(small(simple_run("a", 20 * HOUR), hours=hours, rules=rules))


def test_an_exception_for_one_plate_needs_sleep_hours_too() -> None:
    hours = replace(DEMO_HOURS, sleep=None)
    run = simple_run("a", 20 * HOUR)

    assert plan(small(run, hours=hours)).status is PlanStatus.OPTIMAL

    with pytest.raises(InvalidProblemError):
        plan(small(replace(run, no_overnight_running=True), hours=hours))


def test_the_earliest_moment_says_whether_it_is_proven() -> None:
    run_ids = tuple(run.id for run in enclosure().runs)
    due = Deadline("due", "Due", run_ids, local("2026-01-14 12:00"), hard=True)

    hurried = plan(enclosure(deadlines=(due,), budget=Budget(max_steps=50)), with_proposals=False)
    thorough = plan(enclosure(deadlines=(due,)), with_proposals=False)
    [guess] = hurried.blockers
    [best] = thorough.blockers

    assert local_text(best.earliest_at) == "Fri 16 Jan 21:04:10"
    assert best.earliest_is_proven
    assert guess.earliest_at is not None
    assert not guess.earliest_is_proven
