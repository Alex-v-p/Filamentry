"""Whose turn it is: pinned places, the project that goes first, and a plate without its slice."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    AcceptedPlace,
    Allowances,
    BlockerKind,
    CompletedRun,
    Dependency,
    PlacePin,
    PlanningProblem,
    PlanResult,
    PlanStatus,
    ProposalKind,
    Rules,
)
from filamentry.planner.engine.violations import ViolationKind

from .test_planner_engine_support import (
    CC2,
    MAIN_PLATES,
    MONDAY_EVENING,
    changed_run,
    finish_text,
    local_text,
    planned_ids,
    run_of,
    simple_run,
    small,
    spool_of,
    thursday,
)

HOUR = 3600


def order_of(result: PlanResult) -> str:
    return "".join(run.run_id for run in result.planned)


def three(**changes: object) -> PlanningProblem:
    runs = (simple_run("a", HOUR), simple_run("b", HOUR), simple_run("c", HOUR))

    return small(*runs, **changes)


# --- Places --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pins", "places"),
    [
        ((PlacePin("a", 3),), {"a": 3}),
        ((PlacePin("a", 9),), {"a": 3}),
        ((PlacePin("a", 9), PlacePin("b", 8)), {"a": 3, "b": 2}),
        ((PlacePin("a", 9), PlacePin("b", 1)), {"a": 3, "b": 1}),
    ],
    ids=["last", "past-the-end", "two-past-the-end", "both-ends"],
)
def test_a_pin_is_a_place_in_the_plan(pins: tuple[PlacePin, ...], places: dict[str, int]) -> None:
    result = plan(three(place_pins=pins))

    assert result.status is PlanStatus.OPTIMAL
    assert {run_id: run_of(result, run_id).position for run_id in places} == places


def test_a_place_before_the_test_print_is_named_with_the_nearest_possible_one() -> None:
    result = plan(three(place_pins=(PlacePin("b", 1),), dependencies=(Dependency("a", "b"),)))
    [blocker] = result.blockers
    [release] = [item for item in result.proposals if item.kind is ProposalKind.RELEASE_PIN]

    assert (blocker.kind, blocker.run_ids) == (BlockerKind.PLACE_PIN, ("b",))
    assert (blocker.place, blocker.possible_place) == (1, 2)
    assert blocker.blocks_everything
    assert release.relaxes is BlockerKind.PLACE_PIN


def test_two_plates_on_one_place_are_not_solved_in_silence() -> None:
    result = plan(three(place_pins=(PlacePin("a", 2), PlacePin("b", 2))))

    assert [blocker.kind for blocker in result.blockers] == [BlockerKind.PLACE_PIN]


def test_a_plate_without_its_slice_cannot_be_pinned_to_the_first_place() -> None:
    """Another run can go, so the order is impossible although each rule on its own is not."""
    problem = replace(
        three(place_pins=(PlacePin("a", 1),)),
        runs=(
            replace(simple_run("a", HOUR), waits_for_slice=True, not_before=MONDAY_EVENING),
            simple_run("b", HOUR),
        ),
    )
    result = plan(problem)

    assert [blocker.kind for blocker in result.blockers] == [BlockerKind.PLACE_PIN]


# --- The project that goes first -----------------------------------------------------------------


def test_the_first_project_goes_before_a_faster_order() -> None:
    runs = (
        simple_run("a", 2 * HOUR),
        simple_run("b", 3 * HOUR),
        simple_run("l", 750 * 60),
    )
    free = plan(small(*runs))
    first = plan(small(*runs, first_run_ids=("l",)))

    assert order_of(free)[0] != "l"
    assert order_of(first)[0] == "l"
    assert first.status is PlanStatus.OPTIMAL


def test_others_go_while_the_first_project_waits_for_its_test() -> None:
    """``z`` can't start before its test is off the bed, so the order is test, ``z``, other."""
    runs = (simple_run("o", HOUR), simple_run("t", HOUR), simple_run("z", HOUR))
    problem = small(*runs, dependencies=(Dependency("t", "z"),), first_run_ids=("t", "z"))
    assert order_of(plan(problem)) == "tzo"

    only_z = replace(problem, first_run_ids=("z",))
    order = order_of(plan(only_z))
    assert order.index("z") == order.index("t") + 1


def test_others_go_while_the_hours_keep_the_first_project_waiting() -> None:
    """Ten hours without the night can't start on Monday evening. One hour can."""
    long = replace(simple_run("l", 10 * HOUR), no_overnight_running=True)
    result = plan(small(long, simple_run("s", HOUR), first_run_ids=("l",)))

    assert order_of(result) == "sl"
    assert local_text(result.planned[0].start_at) == "Mon 12 Jan 18:00:00"
    assert local_text(result.planned[1].start_at) == "Tue 13 Jan 07:00:00"


def test_a_pinned_place_goes_before_the_first_project() -> None:
    result = plan(three(first_run_ids=("a", "b"), place_pins=(PlacePin("c", 1),)))

    assert result.status is PlanStatus.OPTIMAL
    assert order_of(result)[0] == "c"


# --- A plate that waits for its slice ------------------------------------------------------------


def test_a_plate_without_its_slice_is_not_the_next_one() -> None:
    late = replace(simple_run("a", HOUR), waits_for_slice=True, not_before=MONDAY_EVENING, rank=1)
    other = replace(simple_run("b", HOUR), rank=2)

    assert order_of(plan(small(late, other))) == "ba"
    assert order_of(plan(small(late))) == "a"
    assert order_of(plan(small(late, other, dependencies=(Dependency("a", "b"),)))) == "ab"


def test_a_plate_starts_after_a_whole_swap_from_its_date() -> None:
    late = replace(simple_run("a", HOUR), not_before=MONDAY_EVENING + timedelta(hours=4))
    # There is a quarter of an hour until 22:15; at 22:50 it would no longer fit.
    assert local_text(plan(small(late)).planned[0].start_at) == "Mon 12 Jan 22:15:00"

    later = replace(late, not_before=MONDAY_EVENING + timedelta(hours=4, minutes=50))
    assert local_text(plan(small(later)).planned[0].start_at) == "Tue 13 Jan 07:15:00"


def without_a_date(**figures: object) -> PlanningProblem:
    """The first test has to be printed again, and nobody knows when the new slice is there."""
    problem = thursday(["01", *MAIN_PLATES[2:]])
    problem = replace(
        problem,
        completed=(CompletedRun("02"),),
        runs=(*problem.runs, replace(simple_run("hook", HOUR), rank=40)),
    )

    return changed_run(problem, "01", waits_for_slice=True, **figures)


def test_without_a_date_only_what_waits_has_no_times() -> None:
    problem = without_a_date()
    result = plan(problem)

    assert result.status is PlanStatus.OPTIMAL
    assert result.undated_run_ids == ("01", *MAIN_PLATES[2:])
    assert result.planned[0].run_id == "hook"
    assert local_text(result.planned[0].start_at) == "Thu 15 Jan 19:16:00"
    assert result.planned[1].run_id == "01"

    # They keep their spools and grams, and nobody knows when the plan ends.
    assert all(run.start_at is None and run.channels[0].uses for run in result.planned[1:])
    assert result.totals.reserved_g == 1209 - 55 + 14
    assert (finish_text(result), result.totals.project_complete_at) == (None, None)
    assert result.totals.print_s is not None
    assert result.has_clock_times


def test_without_old_figures_nothing_is_held_and_nothing_is_zero() -> None:
    [need] = simple_run("01", 1, grams=None).channels
    problem = without_a_date(duration_s=None, channels=(need,))
    result = plan(problem)

    assert planned_ids(result) == {run.id for run in problem.runs}
    assert run_of(result, "01").channels == ()
    assert result.totals.print_s is None
    assert result.totals.reserved_g == 1209 - 27 - 55 + 14


def test_only_undated_plates_still_get_their_spools() -> None:
    late = replace(simple_run("a", HOUR, grams="15"), waits_for_slice=True)
    result = plan(small(late))

    assert result.status is PlanStatus.OPTIMAL
    assert (spool_of(result, "a"), result.totals.visits) == ("Black", None)
    assert result.totals.reserved_g == Decimal(20)


# --- The accepted plan ---------------------------------------------------------------------------


def test_calculating_again_keeps_the_accepted_order_and_spools() -> None:
    """Any order of three equal prints ends at the same moment."""
    accepted = (
        AcceptedPlace("c", 1, ((1, "two"),)),
        AcceptedPlace("a", 2, ((1, "one"),)),
        AcceptedPlace("b", 3, ((1, "two"),)),
    )
    spools = tuple(replace(three().spools[0], id=name, label=name) for name in ("one", "two"))
    result = plan(
        three(accepted=accepted, spools=spools, rules=Rules(fewer_loads=False)),
        with_proposals=False,
    )

    assert order_of(result) == "cab"
    assert {run_id: spool_of(result, run_id) for run_id in "abc"} == {
        "a": "one",
        "b": "two",
        "c": "two",
    }


def test_between_equal_orders_the_lowest_plate_number_goes_first() -> None:
    runs = tuple(replace(run, rank=rank) for run, rank in zip(three().runs, (3, 1, 2), strict=True))

    assert order_of(plan(small(*runs))) == "bca"


# --- The checker finds it by itself --------------------------------------------------------------

type _Rule = Callable[[PlanningProblem], PlanningProblem]


@pytest.mark.parametrize(
    ("rule", "kind"),
    [
        (lambda p: replace(p, place_pins=(PlacePin("a", 3),)), ViolationKind.PIN_IGNORED),
        (lambda p: replace(p, first_run_ids=("c",)), ViolationKind.PROJECT_NOT_FIRST),
        (
            lambda p: changed_run(p, "a", waits_for_slice=True, not_before=p.as_of),
            ViolationKind.SLICE_IS_MISSING,
        ),
        (
            lambda p: changed_run(p, "c", not_before=p.as_of + timedelta(days=9)),
            ViolationKind.STARTS_TOO_EARLY,
        ),
        (
            lambda p: replace(p, printers=(replace(CC2, swap_before_first=True),)),
            ViolationKind.OUTSIDE_OPERATOR_HOURS,
        ),
        (
            lambda p: replace(p, allowances=Allowances(swap_before_every_start=True)),
            ViolationKind.SPLIT_SWAP,
        ),
        (lambda p: changed_run(p, "a", waits_for_slice=True), ViolationKind.TIME_WITHOUT_A_DATE),
    ],
    ids=["place", "first", "slice", "not-before", "swap", "one-swap", "no-date"],
)
def test_a_plan_made_without_the_rule_breaks_it(rule: _Rule, kind: ViolationKind) -> None:
    """One print a day, from 07:00 until 16:00, that comes off the same evening."""
    ranked = tuple(replace(run, rank=n, duration_s=9 * HOUR) for n, run in enumerate(three().runs))
    problem = small(*ranked, rules=Rules(no_overnight_running=True, finish_tolerance_s=0))
    result = plan(problem)

    assert order_of(result) == "abc"
    assert kind in {item.kind for item in check_plan(rule(problem), result)}
