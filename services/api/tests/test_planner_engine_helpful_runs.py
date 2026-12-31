"""Optional runs that help the needed ones: they fill a place, or take a print off the bed."""

from dataclasses import replace
from datetime import timedelta

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from filamentry.planner.engine.calendar import to_instant
from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.oracle_choice import choose_and_enumerate
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    Allowances,
    BlockerKind,
    Budget,
    Deadline,
    Dependency,
    Level,
    PlacePin,
    PlanningProblem,
    PlanResult,
    PlanStatus,
    Rules,
    UnplacedReason,
)

from .test_planner_engine_support import (
    MONDAY_EVENING,
    local,
    planned_ids,
    simple_run,
    small,
    thursday,
)

HOUR = 3600
HALF_HOUR = 1800
FRIDAY_EVENING = local("2026-01-16 20:30")
ONE_SWAP = Allowances(swap_before_every_start=True)


def seconds_late(result: PlanResult) -> object:
    """0 when none of the planned runs has a deadline."""
    return {level.level: level.value for level in result.levels}.get(Level.SOFT_DEADLINES, 0)


@pytest.mark.parametrize("hours_of_r1", [20, 30])
def test_a_run_is_never_added_without_the_one_it_waits_for(hours_of_r1: int) -> None:
    """r3 takes r2 off the bed earlier, so r2 meets its deadline with r3 and not alone."""
    due = Deadline("due", "Due", ("r1", "r2"), local("2026-01-18 08:30"), hard=False)
    problem = small(
        replace(simple_run("r0", 8 * HOUR), no_overnight_running=True),
        replace(simple_run("r1", hours_of_r1 * HOUR), optional=True),
        replace(simple_run("r2", 25 * HALF_HOUR), optional=True, no_overnight_running=True),
        replace(simple_run("r3", 4 * HOUR), optional=True),
        as_of=FRIDAY_EVENING,
        dependencies=(Dependency("r2", "r3"),),
        deadlines=(due,),
        allowances=ONE_SWAP,
    )
    result = plan(problem)
    best = choose_and_enumerate(problem)

    assert check_plan(problem, result) == ()
    assert planned_ids(result) == best.run_ids
    assert best.answer is not None
    assert seconds_late(result) == best.answer.seconds_late


def pinned_behind_an_optional_run(*, hard: bool) -> PlanningProblem:
    """r1 can only be second when r2 goes first, because r3 waits for r1."""
    due = Deadline("due", "Due", ("r3",), local("2026-01-16 20:00"), hard, at_finish=True)

    return small(
        simple_run("r1", 3 * HOUR),
        replace(simple_run("r2", HOUR), optional=True),
        simple_run("r3", 30 * HOUR),
        as_of=FRIDAY_EVENING - timedelta(hours=2),
        dependencies=(Dependency("r1", "r3"),),
        place_pins=(PlacePin("r1", 2),),
        deadlines=(due,),
        allowances=ONE_SWAP,
    )


def test_a_missed_wish_does_not_make_a_pinned_place_impossible() -> None:
    result = plan(pinned_behind_an_optional_run(hard=False))

    assert result.status is PlanStatus.OPTIMAL
    assert result.blockers == ()
    assert [run.run_id for run in result.planned] == ["r2", "r1", "r3"]
    assert seconds_late(result) not in {0, None}


def test_a_deadline_that_must_be_met_is_blamed_and_not_the_pin() -> None:
    result = plan(pinned_behind_an_optional_run(hard=True), with_proposals=False)
    [blocker] = result.blockers

    assert (blocker.kind, blocker.run_ids) == (BlockerKind.HARD_DEADLINE, ("r3",))
    assert blocker.blocks_everything


def test_a_pin_no_choice_can_hold_is_still_blamed() -> None:
    """Without r2 nothing can go before r1."""
    problem = pinned_behind_an_optional_run(hard=False)
    runs = tuple(run for run in problem.runs if run.id != "r2")
    [blocker] = plan(replace(problem, runs=runs), with_proposals=False).blockers

    assert (blocker.kind, blocker.possible_place) == (BlockerKind.PLACE_PIN, 1)


def test_two_pinned_optional_runs_that_need_each_other_are_both_planned() -> None:
    due = Deadline("due", "Due", ("a",), MONDAY_EVENING, hard=False)
    problem = small(
        simple_run("a", 2 * HOUR),
        replace(simple_run("b", HOUR), optional=True),
        replace(simple_run("c", HOUR), optional=True),
        place_pins=(PlacePin("b", 3), PlacePin("c", 2)),
        deadlines=(due,),
    )
    result = plan(problem)

    assert [run.run_id for run in result.planned] == ["a", "c", "b"]
    assert result.status is PlanStatus.OPTIMAL


# --- On a large plan -----------------------------------------------------------------------------


def enclosure_three_times(*, with_optional: bool) -> PlanningProblem:
    """27 plates, of which every 06 and 09 is optional. The needed ones can't be in time."""
    once = thursday()
    runs = tuple(
        replace(
            run,
            id=f"{copy}-{run.id}",
            rank=int(run.id) * 10 + copy,
            optional=run.id in {"06", "09"},
        )
        for copy in range(3)
        for run in once.runs
    )[:27]
    kept = tuple(run for run in runs if with_optional or not run.optional)
    kept_ids = {run.id for run in kept}
    gates = tuple(
        replace(
            gate,
            id=f"{copy}-{gate.id}",
            tests=tuple(f"{copy}-{test}" for test in gate.tests),
            dependents=tuple(
                f"{copy}-{plate}" for plate in gate.dependents if f"{copy}-{plate}" in kept_ids
            ),
        )
        for copy in range(3)
        for gate in once.gates
    )
    spools = tuple(
        replace(item, id=f"{item.id}-{copy}") for copy in range(3) for item in once.spools
    )
    needed_ids = tuple(run.id for run in runs if not run.optional)
    due = Deadline("due", "Due", needed_ids, local("2026-01-20 20:00"), hard=False)

    return replace(
        once,
        runs=kept,
        gates=gates,
        spools=spools,
        deadlines=(due,),
        budget=Budget(max_steps=100_000),
    )


def test_a_rough_figure_never_lets_optional_runs_make_the_needed_ones_later() -> None:
    """Too large to prove anything: the short searches liked a choice that was 17 hours later."""
    problem = enclosure_three_times(with_optional=True)
    result = plan(problem, with_proposals=False)
    without = plan(enclosure_three_times(with_optional=False), with_proposals=False)
    late = seconds_late(result)
    late_without = seconds_late(without)

    assert isinstance(late, int)
    assert isinstance(late_without, int)
    assert 0 < late <= late_without
    assert result.status is PlanStatus.FEASIBLE
    assert check_plan(problem, result) == ()


# --- Against plain enumeration -------------------------------------------------------------------


@st.composite
def problems_where_a_run_can_help(draw: st.DrawFn) -> PlanningProblem:
    """Four runs, some optional, with waiting, pinned places and a deadline that is often missed."""
    ids = ("a", "b", "c", "d")
    runs = [
        replace(
            simple_run(run_id, HALF_HOUR * draw(st.sampled_from([2, 6, 8, 16, 25, 40, 60]))),
            rank=rank,
            optional=draw(st.sampled_from([True, True, False])),
        )
        for rank, run_id in enumerate(ids)
    ]
    # A longer run could never be printed during the day, whatever the others do.
    runs = [
        replace(run, no_overnight_running=draw(st.sampled_from([None, None, True])))
        if (run.duration_s or 0) <= 25 * HALF_HOUR
        else run
        for run in runs
    ]
    # Never the other way round, so nothing waits for itself.
    pairs = [("a", "b"), ("b", "c"), ("c", "d"), ("a", "d")]
    waits = draw(st.lists(st.sampled_from(pairs), max_size=2, unique=True))
    pinned = draw(st.lists(st.sampled_from(ids), max_size=2, unique=True))
    places = draw(st.permutations([1, 2, 3, 4]))
    as_of = draw(st.sampled_from([MONDAY_EVENING, FRIDAY_EVENING]))
    due = Deadline(
        "due",
        "Due",
        tuple(draw(st.sampled_from(["abcd", "ab", "bc", "d"]))),
        as_of + timedelta(minutes=30 * draw(st.integers(2, 90))),
        hard=False,
        at_finish=draw(st.booleans()),
    )

    return small(
        *runs,
        as_of=as_of,
        dependencies=tuple(Dependency(before, after) for before, after in waits),
        place_pins=tuple(PlacePin(r, place) for r, place in zip(pinned, places, strict=False)),
        deadlines=(due,),
        allowances=Allowances(swap_before_every_start=draw(st.sampled_from([True, True, False]))),
        rules=Rules(fewer_loads=False, avoid_leftovers=False),
    )


@given(problem=problems_where_a_run_can_help())
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_the_choice_agrees_with_plain_enumeration(problem: PlanningProblem) -> None:
    result = plan(problem, with_proposals=False)

    # Which must rule goes first when they contradict each other is not for this comparison.
    if result.blockers:
        needed = {run.id for run in problem.runs if not run.optional}
        best = choose_and_enumerate(problem)
        assert not needed <= best.run_ids
        return

    best = choose_and_enumerate(problem)

    assert check_plan(problem, result) == ()
    assert planned_ids(result) == best.run_ids

    if best.answer is not None:
        assert seconds_late(result) == best.answer.seconds_late
        assert result.totals.last_print_finish_at == to_instant(best.answer.finish)

    assert {item.reason for item in result.unplaced} <= {UnplacedReason.OPTIONAL_NO_TIME}
    assert result.status is PlanStatus.OPTIMAL
