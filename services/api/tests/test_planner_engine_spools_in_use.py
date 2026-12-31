"""A print outside the plan uses a spool: lines that were there may stay, nothing new comes."""

from dataclasses import replace
from decimal import Decimal

import pytest

from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    BlockerKind,
    HeldLine,
    PlanningProblem,
    PlanStatus,
    ProposalKind,
    UnplacedReason,
)
from filamentry.planner.engine.violations import ViolationKind

from .test_planner_engine_support import (
    ALL_PLATES,
    MAIN_PLATES,
    changed_run,
    changed_spool,
    finish_text,
    grams,
    planned_ids,
    simple_run,
    small,
    spool,
    spool_of,
    thursday,
    times_of,
)

HOUR = 3600
NOTHING = Decimal(0)

# Where the accepted plan has every plate, with its reserve.
HELD = {
    "Black A": {"01": 27, "05": 147},
    "Black B": {"06": 150},
    "Black C": {"10": 162},
    "Black D": {"11": 158},
    "White": {"02": 55, "03": 49, "04": 314, "07": 49, "08": 49, "09": 49},
}


def while_the_label_prints(problem: PlanningProblem) -> PlanningProblem:
    """The accepted plan holds its lines, and the label uses Black A and White."""
    in_use = {"Black A", "White"}
    spools = tuple(
        replace(
            item,
            new_g=NOTHING if item.id in in_use else None,
            held=tuple(HeldLine(p, 1, Decimal(g)) for p, g in HELD[item.id].items()),
        )
        for item in problem.spools
    )

    return replace(problem, spools=spools)


def with_sleeves(problem: PlanningProblem, count: int) -> PlanningProblem:
    sleeves = tuple(
        replace(simple_run(f"sleeve-{number}", 52 * 60, grams="12.7"), rank=20 + number)
        for number in range(1, count + 1)
    )

    return replace(problem, runs=(*problem.runs, *sleeves))


def test_the_accepted_plan_stays_possible_on_spools_in_use() -> None:
    result = plan(while_the_label_prints(thursday()))

    assert result.status is PlanStatus.OPTIMAL
    assert result.totals.reserved_g == 1209
    assert {plate for plate in MAIN_PLATES if spool_of(result, plate) == "Black A"} == {"01", "05"}


def test_one_of_two_sleeves_fits_and_nothing_new_goes_on_black_a() -> None:
    result = plan(with_sleeves(while_the_label_prints(thursday()), 2))
    [blocker] = result.blockers

    assert planned_ids(result) == {*MAIN_PLATES, "sleeve-1"}
    assert {plate: spool_of(result, plate) for plate in ("sleeve-1", "10", "11")} == {
        "sleeve-1": "Black C",
        "10": "Black D",
        "11": "Black C",
    }
    assert all(spool_of(result, plate) != "Black A" for plate in ("sleeve-1", "06", "10", "11"))
    assert finish_text(result) == "Mon 19 Jan 09:49:10"
    assert blocker.run_ids == ("sleeve-2",)

    # With every plate where this plan has it. Moving others around would bring it down to 8 g.
    [left_out] = result.unplaced
    closest = left_out.short_beside_plan[0]
    assert (closest.spool_id, closest.short_g) == ("Black B", Decimal(9))
    assert (blocker.spool_id, blocker.short_g) == ("Black C", Decimal(8))


def test_two_sleeves_with_another_black_spool() -> None:
    problem = with_sleeves(while_the_label_prints(thursday()), 2)
    result = plan(replace(problem, spools=(*problem.spools, spool("Black E", "Black", "1000"))))

    assert result.status is PlanStatus.OPTIMAL
    assert str(finish_text(result)).startswith("Mon 19 Jan 13:05")


def test_the_optional_plate_is_short_against_everything_on_the_spool() -> None:
    result = plan(while_the_label_prints(thursday(ALL_PLATES)))
    [blocker] = result.blockers

    assert (blocker.kind, blocker.run_ids) == (BlockerKind.SPOOL_CAPACITY, ("12",))
    assert (blocker.spool_id, blocker.short_g) == ("White", Decimal(16))


def test_a_first_plan_while_the_label_prints_has_only_plate_01() -> None:
    problem = thursday()
    problem = changed_spool(problem, "Black A", new_g=NOTHING)
    result = plan(changed_spool(problem, "White", new_g=NOTHING))
    left_out = {item.run_id: item for item in result.unplaced}

    assert planned_ids(result) == {"01"}
    assert times_of(result, "01") == ("Thu 15 Jan 19:16:00", "Thu 15 Jan 21:25:51")
    assert spool_of(result, "01") in {"Black B", "Black C", "Black D"}
    assert result.blockers[0].kind is BlockerKind.SPOOL_IN_USE
    assert result.blockers[0].run_ids == ("02",)
    assert left_out["02"].in_use_spool_ids == ("White",)
    assert left_out["04"].reason is UnplacedReason.WAITS_FOR_UNPLACED
    assert len(left_out) == 10


@pytest.mark.parametrize(("held", "stays"), [("20", True), ("19", False)])
def test_a_line_stays_for_no_more_grams_than_it_had(held: str, stays: bool) -> None:
    """The run asks 20 g now. With 19 g held it is a new line."""
    in_use = replace(
        spool("in use", "Black", "100"),
        new_g=NOTHING,
        held=(HeldLine("run", 1, Decimal(held)),),
    )
    result = plan(small(simple_run("run", HOUR, grams="15"), spools=(in_use,)))

    assert (planned_ids(result) == {"run"}) is stays


def test_what_one_run_leaves_behind_is_not_for_another_new_one() -> None:
    """``gone`` held 50 g here and isn't planned any more. A copy asks the same grams."""
    in_use = replace(
        spool("in use", "Black", "100"),
        new_g=Decimal(5),
        held=(HeldLine("gone", 1, Decimal(50)),),
    )
    result = plan(small(simple_run("copy", HOUR, grams="15"), spools=(in_use,)))

    assert planned_ids(result) == set()
    assert result.blockers[0].kind is BlockerKind.SPOOL_IN_USE
    assert (result.blockers[0].needed_g, result.blockers[0].available_g) == grams(20, 5)


def test_new_lines_share_what_there_is_for_them() -> None:
    in_use = replace(spool("in use", "Black", "100"), new_g=Decimal(39))
    runs = (simple_run("a", HOUR, grams="15"), simple_run("b", HOUR, grams="15"))
    result = plan(small(*runs, spools=(in_use,)))

    assert len(result.planned) == 1


def test_a_spool_that_is_really_short_keeps_none_of_its_lines_by_right() -> None:
    held = (HeldLine("a", 1, Decimal(20)), HeldLine("b", 1, Decimal(20)))
    in_use = replace(spool("in use", "Black", "39"), new_g=NOTHING, held=held)
    runs = (
        replace(simple_run("a", HOUR, grams="15"), rank=1),
        replace(simple_run("b", HOUR, grams="15"), rank=2),
    )
    result = plan(small(*runs, spools=(in_use,)))

    assert planned_ids(result) == {"a"}
    assert result.unplaced[0].shortfalls[0].short_g == 1


def test_a_second_try_is_a_new_line() -> None:
    """The risk of a failure counts with what new lines may use, not with what the first held."""
    in_use = replace(
        spool("in use", "Black", "500"), new_g=NOTHING, held=(HeldLine("run", 1, Decimal(20)),)
    )
    run = simple_run("run", HOUR, grams="15")
    problem = small(run, spools=(in_use,))

    assert [risk.run_id for risk in plan(problem).retry_risks] == ["run"]
    assert plan(changed_spool(problem, "in use", new_g=None)).retry_risks == ()


def test_weighing_again_is_only_proposed_when_the_caller_says_it_may_help() -> None:
    problem = while_the_label_prints(thursday(ALL_PLATES))
    kinds = [item.kind for item in plan(problem).proposals]

    assert ProposalKind.WEIGH_AGAIN not in kinds
    assert kinds[0] is ProposalKind.LEAVE_OUT_OPTIONAL
    assert len(kinds) <= 3

    problem = changed_spool(problem, "White", weigh_may_help=True)
    assert [item.kind for item in plan(problem).proposals] == [
        ProposalKind.LEAVE_OUT_OPTIONAL,
        ProposalKind.WEIGH_AGAIN,
        ProposalKind.LARGER_SPOOL,
    ]


def test_another_colour_is_only_an_idea_the_part_accepts() -> None:
    def colours(accepted: tuple[str, ...] | None) -> list[str | None]:
        problem = thursday(ALL_PLATES)
        [need] = next(run for run in problem.runs if run.id == "12").channels
        problem = changed_run(problem, "12", channels=(replace(need, other_colours=accepted),))
        problem = replace(problem, budget=replace(problem.budget, most_proposals=12))
        ideas = [i for i in plan(problem).proposals if i.kind is ProposalKind.OTHER_COLOUR]

        assert all(idea.outcome is None for idea in ideas)

        return [idea.colour for idea in ideas]

    assert colours(None) == ["Black"]
    assert colours(("black", "Red")) == ["Black"]
    assert colours(()) == []


def test_the_checker_counts_new_lines_by_itself() -> None:
    problem = small(simple_run("run", HOUR, grams="15"), spools=(spool("one", "Black", "100"),))
    result = plan(problem)
    in_use = changed_spool(problem, "one", new_g=Decimal(19))

    assert {item.kind for item in check_plan(in_use, result)} == {
        ViolationKind.TOO_MUCH_ON_A_SPOOL_IN_USE
    }

    held = changed_spool(in_use, "one", held=(HeldLine("run", 1, Decimal(20)),))
    assert check_plan(held, result) == ()
