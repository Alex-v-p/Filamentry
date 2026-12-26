"""How much the accepted plan counts against "Avoid small leftovers" (D5, order of what counts)."""

from dataclasses import replace
from decimal import Decimal

import pytest

from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    AcceptedPlace,
    HeldLine,
    Level,
    PlanningProblem,
    PlanResult,
    PlanStatus,
    Printer,
    Rules,
)

from .test_planner_engine_support import (
    changed_spool,
    local,
    planned_ids,
    simple_run,
    small,
    spool,
    spool_of,
    thursday,
)

HOUR = 3600
BLACKS = ("Black A", "Black B", "Black C", "Black D")

BOTH_WISHES = Rules(fewer_loads=True, avoid_leftovers=True)
WISH_GOES_FIRST = replace(BOTH_WISHES, leftovers_first=True)


def places_of(result: PlanResult) -> tuple[AcceptedPlace, ...]:
    """This plan, once it is accepted."""
    return tuple(
        AcceptedPlace(run.run_id, run.position, ((1, run.channels[0].uses[0].spool_id),))
        for run in result.planned
    )


def nothing_prints(**changes: object) -> PlanningProblem:
    """The eleven plates on Thursday 18:10, with every spool free."""
    changes = {"as_of": local("2026-01-15 18:10"), "active": (), **changes}

    return thursday(**changes)  # type: ignore[arg-type]


def reserved_on(result: PlanResult) -> dict[str, Decimal]:
    return {item.spool_id: item.reserved_g for item in result.spools if item.reserved_g}


def black_spools_nearly_empty(result: PlanResult) -> int:
    left = {item.spool_id: item.expected_leftover_g for item in result.spools}

    return sum(0 < left[black] < 50 for black in BLACKS)


@pytest.fixture(scope="module")
def sample_plan() -> PlanResult:
    """Made with both wishes off. It leaves all four black spools nearly empty."""
    result = plan(nothing_prints(), with_proposals=False)

    assert sorted(reserved_on(result).values()) == [150, 158, 162, 174, 565]
    assert black_spools_nearly_empty(result) == 4

    return result


def test_an_accepted_plan_does_not_change_spools_only_for_leftovers(
    sample_plan: PlanResult,
) -> None:
    accepted = places_of(sample_plan)
    again = plan(nothing_prints(accepted=accepted, rules=BOTH_WISHES), with_proposals=False)

    assert again.status is PlanStatus.OPTIMAL
    assert again.planned == sample_plan.planned
    assert reserved_on(again) == reserved_on(sample_plan)


def test_a_wish_switched_on_since_goes_before_the_accepted_plan(sample_plan: PlanResult) -> None:
    accepted = places_of(sample_plan)
    problem = nothing_prints(accepted=accepted, rules=WISH_GOES_FIRST)
    changed = plan(problem, with_proposals=False)

    assert check_plan(problem, changed) == ()
    assert changed.status is PlanStatus.OPTIMAL
    assert black_spools_nearly_empty(changed) == 3

    # Accepted in its turn, that plan stays as it is.
    kept = plan(
        nothing_prints(accepted=places_of(changed), rules=BOTH_WISHES), with_proposals=False
    )
    assert kept.planned == changed.planned


@pytest.mark.parametrize("rules", [BOTH_WISHES, WISH_GOES_FIRST])
def test_without_an_accepted_plan_the_wish_always_counts(rules: Rules) -> None:
    result = plan(nothing_prints(rules=rules), with_proposals=False)

    assert result.status is PlanStatus.OPTIMAL
    assert black_spools_nearly_empty(result) == 3


@pytest.mark.parametrize("rules", [BOTH_WISHES, WISH_GOES_FIRST])
def test_plates_stay_on_spools_that_the_label_uses(sample_plan: PlanResult, rules: Rules) -> None:
    """While it prints, nothing new goes on Black A, and there is no other division without it."""
    problem = thursday(accepted=places_of(sample_plan), rules=rules)

    for name in ("Black A", "White"):
        held = tuple(
            HeldLine(run.run_id, 1, run.channels[0].uses[0].reserved_g)
            for run in sample_plan.planned
            if spool_of(sample_plan, run.run_id) == name
        )
        problem = changed_spool(problem, name, new_g=Decimal(0), held=held)

    result = plan(problem, with_proposals=False)

    assert reserved_on(result) == reserved_on(sample_plan)


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        (BOTH_WISHES, [Level.MOVED_PLACES, Level.MOVED_SPOOLS, Level.UNUSABLE_LEFTOVERS]),
        (WISH_GOES_FIRST, [Level.UNUSABLE_LEFTOVERS, Level.MOVED_PLACES, Level.MOVED_SPOOLS]),
    ],
)
def test_the_levels_are_listed_in_the_order_that_counted(
    sample_plan: PlanResult, rules: Rules, expected: list[Level]
) -> None:
    problem = nothing_prints(accepted=places_of(sample_plan), rules=rules)
    levels = [level.level for level in plan(problem, with_proposals=False).levels]

    assert levels[-4:] == [Level.SPOOL_LOADS, *expected]


@pytest.mark.parametrize("printers", [1, 2])
def test_spools_stay_when_there_are_too_many_divisions_to_try(printers: int) -> None:
    """Ten plates on four spools that each hold them all: over a million divisions."""
    names = [f"spool-{number}" for number in range(4)]
    runs = [simple_run(f"run-{number}", HOUR) for number in range(10)]
    accepted = tuple(
        AcceptedPlace(run.id, place, ((1, names[-1 - place % 4]),))
        for place, run in enumerate(runs, start=1)
    )
    problem = small(
        *runs,
        spools=tuple(spool(name, "Black", "1000") for name in names),
        printers=tuple(Printer(f"cc2-{number}", "CC2", 4) for number in range(printers)),
        accepted=accepted,
        # Fewer spools to load would be a reason to change them.
        rules=Rules(fewer_loads=False),
    )
    result = plan(problem, with_proposals=False)

    assert check_plan(problem, result) == ()
    assert planned_ids(result) == {run.id for run in runs}
    assert {run.run_id: spool_of(result, run.run_id) for run in result.planned} == {
        item.run_id: item.spools[0][1] for item in accepted
    }
