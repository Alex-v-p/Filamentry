"""Which plates are planned when not all can be, and how sure the answer is."""

from dataclasses import replace
from datetime import timedelta

from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    AcceptedPlace,
    Budget,
    Deadline,
    Level,
    PlanResult,
    PlanStatus,
    Run,
    UnplacedReason,
)

from .test_planner_engine_support import (
    MONDAY_EVENING,
    enclosure,
    finish_text,
    planned_ids,
    simple_run,
    small,
    spool,
    thursday,
)

HOUR = 3600


def ranked(run_id: str, rank: int, grams: str, *, optional: bool = False, hours: int = 1) -> Run:
    return replace(simple_run(run_id, hours * HOUR, grams=grams), rank=rank, optional=optional)


def is_proven(result: PlanResult, level: Level) -> bool:
    return next(item.proven for item in result.levels if item.level is level)


def test_as_many_needed_plates_as_possible_not_the_first_that_fit() -> None:
    """One large plate has the lowest number, but without it two others fit."""
    runs = (ranked("large", 1, "80"), ranked("b", 2, "40"), ranked("c", 3, "40"))
    result = plan(small(*runs, spools=(spool("one", "Black", "95"),)))

    assert planned_ids(result) == {"b", "c"}
    assert is_proven(result, Level.NEEDED_PLANNED)


def test_two_plates_out_of_five_are_chosen_together() -> None:
    """Reserves 47, 47, 30, 30 and 30 g on two spools of 80 g: three fit in one way only."""
    amounts = {"a": "40", "b": "40", "c": "25", "d": "25", "e": "25"}
    runs = [ranked(name, rank, grams) for rank, (name, grams) in enumerate(amounts.items())]
    spools = (spool("one", "Black", "80"), spool("two", "Black", "80"))
    result = plan(small(*runs, spools=spools))

    assert planned_ids(result) == {"a", "b", "c", "d"}
    assert [item.run_id for item in result.unplaced] == ["e"]


def test_between_equal_plates_the_lower_number_stays() -> None:
    """The identifiers are the other way round, and would decide without ranks."""
    runs = (ranked("a", 2, "40"), ranked("b", 1, "40"))
    result = plan(small(*runs, spools=(spool("one", "Black", "60"),)))

    assert planned_ids(result) == {"b"}


def test_an_optional_plate_never_makes_the_deadline_worse() -> None:
    due = Deadline("due", "Due", ("a", "x"), MONDAY_EVENING + timedelta(hours=3), hard=False)
    runs = (ranked("a", 1, "10", hours=2), ranked("x", 2, "10", optional=True, hours=2))
    result = plan(small(*runs, deadlines=(due,)))
    [left_out] = result.unplaced

    assert planned_ids(result) == {"a"}
    assert (left_out.run_id, left_out.reason) == ("x", UnplacedReason.OPTIONAL_NO_TIME)
    # Leaving it out is what the ranking asks, so this is the best plan there is.
    assert result.status is PlanStatus.OPTIMAL
    assert result.blockers == ()


def test_an_optional_plate_that_breaks_a_hard_deadline_is_not_a_blocker() -> None:
    """D5: an optional plate is left out, and only a needed one stops the plan."""
    due = Deadline("due", "Due", ("a", "x"), MONDAY_EVENING + timedelta(hours=3), hard=True)
    runs = (ranked("a", 1, "10", hours=2), ranked("x", 2, "10", optional=True, hours=2))
    result = plan(small(*runs, deadlines=(due,)))

    assert planned_ids(result) == {"a"}
    assert result.blockers == ()
    assert result.unplaced[0].reason is UnplacedReason.OPTIONAL_NO_TIME


def test_an_optional_plate_may_end_later_when_nothing_else_is_worse() -> None:
    runs = (ranked("a", 1, "10"), ranked("x", 2, "10", optional=True, hours=12))
    result = plan(small(*runs))
    levels = {level.level: level.value for level in result.levels}

    assert planned_ids(result) == {"a", "x"}
    assert (levels[Level.NEEDED_PLANNED], levels[Level.OPTIONAL_PLANNED]) == (1, 1)


def test_a_test_print_a_needed_plate_waits_for_counts_as_needed() -> None:
    problem = enclosure()
    runs = tuple(replace(run, optional=run.id in {"01", "02"}) for run in problem.runs)

    assert planned_ids(plan(replace(problem, runs=runs))) == {run.id for run in runs}


def test_wishes_that_are_off_have_no_level() -> None:
    levels = {level.level for level in plan(thursday()).levels}

    assert not levels & {Level.SPOOL_LOADS, Level.UNUSABLE_LEFTOVERS, Level.NIGHT_FINISHES}


def test_small_leftovers_are_counted_in_spools() -> None:
    """60 g on one spool leaves 40 g; on the other nothing is left below 50 g."""
    spools = (spool("a", "Black", "100"), spool("b", "Black", "200"))
    result = plan(small(simple_run("run", HOUR, grams="60"), spools=spools))
    levels = {level.level: level.value for level in result.levels}

    assert result.planned[0].channels[0].uses[0].spool_id == "b"
    assert levels[Level.UNUSABLE_LEFTOVERS] == 0


# --- Budget --------------------------------------------------------------------------------------


def test_a_small_budget_still_plans_and_claims_nothing() -> None:
    result = plan(thursday(budget=Budget(max_steps=100)))

    assert result.status is PlanStatus.FEASIBLE
    assert finish_text(result) is not None
    assert not is_proven(result, Level.FASTEST_FINISH)


def test_the_result_says_when_the_clock_and_not_the_steps_stopped_it() -> None:
    ticks = iter(range(1_000_000))
    by_clock = plan(enclosure(budget=Budget(time_limit_s=0.5)), clock=lambda: float(next(ticks)))
    in_time = plan(enclosure(budget=Budget(time_limit_s=60.0)), clock=lambda: 0.0)

    assert by_clock.stopped_by_clock
    assert not in_time.stopped_by_clock
    assert in_time == plan(enclosure())
    assert in_time.steps > 0


def test_a_new_calculation_is_never_worse_than_the_accepted_plan() -> None:
    """With a budget far too small to find the best order, the order in use is tried as well."""
    best = plan(thursday())
    accepted = tuple(
        AcceptedPlace(run.run_id, run.position, ((1, run.channels[0].uses[0].spool_id),))
        for run in best.planned
    )
    hurried = plan(thursday(budget=Budget(max_steps=100), accepted=accepted))

    assert finish_text(hurried) == finish_text(best)
    assert [run.run_id for run in hurried.planned] == [run.run_id for run in best.planned]
