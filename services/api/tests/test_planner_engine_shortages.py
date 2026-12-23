"""What is really short: per channel, with unweighed spools and with pins."""

from dataclasses import replace
from decimal import Decimal

from filamentry.planner.engine.reserve import channel_need
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    Blocker,
    BlockerKind,
    FitGate,
    PlanningProblem,
    PlanResult,
    PlanStatus,
    ProposalKind,
    Rules,
    Run,
    SpoolPin,
    Unplaced,
    UnplacedReason,
)

from .test_planner_engine_support import (
    ALL_PLATES,
    enclosure,
    planned_ids,
    simple_run,
    small,
    spool,
)

HOUR = 3600


def two_colours(run_id: str, *channels: tuple[str, int]) -> Run:
    needs = tuple(
        channel_need(number, "PETG", colour, Decimal(amount))
        for number, (colour, amount) in enumerate(channels, start=1)
    )

    return replace(simple_run(run_id, HOUR), channels=needs)


def only_blocker(result: PlanResult) -> Blocker:
    [blocker] = result.blockers

    return blocker


def only_unplaced(result: PlanResult) -> Unplaced:
    [unplaced] = result.unplaced

    return unplaced


def proposed(result: PlanResult) -> set[ProposalKind]:
    return {item.kind for item in result.proposals}


# --- Spools nobody weighed -----------------------------------------------------------------------


def test_an_unweighed_spool_does_not_hide_a_channel_without_any_spool() -> None:
    whites = (spool("W1", "White", "500"), spool("W2", "White", None))
    result = plan(small(two_colours("a", ("White", 10), ("Red", 20)), spools=whites))

    assert result.status is PlanStatus.INFEASIBLE
    assert only_blocker(result).kind is BlockerKind.NO_MATCHING_SPOOL
    assert only_blocker(result).needed_g == 25


def test_an_unweighed_spool_does_not_hide_a_shortage_on_another_channel() -> None:
    runs = [two_colours(name, ("White", 100), ("Black", 10)) for name in "ab"]
    weighed = (spool("W", "White", "200"), spool("B1", "Black", "500"))
    problem = small(*runs, spools=weighed)

    known = plan(problem)
    with_unweighed = plan(replace(problem, spools=(*weighed, spool("B2", "Black", None))))

    for result in (known, with_unweighed):
        blocker = only_blocker(result)

        assert result.status is PlanStatus.INFEASIBLE
        assert blocker.kind is BlockerKind.SPOOL_CAPACITY
        assert (blocker.spool_id, blocker.short_g) == ("W", Decimal(22))
        assert len(result.planned) == 1

    assert proposed(with_unweighed) == proposed(known) != set()


def test_a_shortage_is_named_when_the_other_channel_is_only_unweighed() -> None:
    """Channel 2 has no weighed spool at all, but weighing it cannot solve channel 1."""
    spools = (spool("W", "White", "50"), spool("B", "Black", None))
    result = plan(small(two_colours("a", ("White", 100), ("Black", 10)), spools=spools))

    assert only_blocker(result).kind is BlockerKind.SPOOL_CAPACITY
    assert (only_blocker(result).spool_id, only_blocker(result).short_g) == ("W", Decimal(61))


def test_only_the_spool_that_could_help_has_to_be_weighed() -> None:
    spools = (
        spool("W1", "White", "50"),
        spool("W2", "White", None),
        spool("B1", "Black", "500"),
        spool("B2", "Black", None),
    )
    result = plan(small(two_colours("a", ("White", 100), ("Black", 10)), spools=spools))

    assert result.status is PlanStatus.FEASIBLE
    assert only_unplaced(result).reason is UnplacedReason.UNKNOWN_SPOOL_AMOUNT
    assert only_unplaced(result).missing == ("spool:W2",)


def test_every_spool_that_has_to_be_weighed_is_named() -> None:
    spools = (spool("W", "White", None), spool("B", "Black", None))
    result = plan(small(two_colours("a", ("White", 10), ("Black", 10)), spools=spools))

    assert only_unplaced(result).missing == ("spool:B", "spool:W")


def test_a_run_that_waits_for_a_weigh_in_leaves_its_filament_to_the_others() -> None:
    unweighed = two_colours("a", ("White", 100), ("Black", 10))
    white = simple_run("b", HOUR, colour="White", grams="100")
    waits = simple_run("c", HOUR, colour="White", grams="1")
    gate = FitGate("gate", "Gate", ("a",), ("c",))
    spools = (spool("W", "White", "250"), spool("B", "Black", None))
    result = plan(small(unweighed, white, waits, spools=spools, gates=(gate,)))
    reasons = {item.run_id: item.reason for item in result.unplaced}

    assert planned_ids(result) == {"b"}
    assert reasons == {
        "a": UnplacedReason.UNKNOWN_SPOOL_AMOUNT,
        "c": UnplacedReason.WAITS_FOR_UNPLACED,
    }


def test_a_shortage_between_runs_that_wait_for_a_weigh_in_is_named_too() -> None:
    runs = [two_colours(name, ("White", 100), ("Black", 10)) for name in "ab"]
    spools = (spool("W", "White", "200"), spool("B", "Black", None))
    result = plan(small(*runs, spools=spools))

    assert (only_blocker(result).spool_id, only_blocker(result).short_g) == ("W", Decimal(22))
    assert {item.reason for item in result.unplaced} == {
        UnplacedReason.BLOCKED,
        UnplacedReason.UNKNOWN_SPOOL_AMOUNT,
    }


def test_a_run_that_can_be_planned_now_goes_before_one_that_cannot() -> None:
    unweighed = two_colours("b", ("White", 100), ("Black", 10))
    spools = (spool("W", "White", "200"), spool("B", "Black", None))
    result = plan(
        small(simple_run("a", HOUR, colour="White", grams="100"), unweighed, spools=spools)
    )

    assert planned_ids(result) == {"a"}
    assert only_blocker(result).run_ids == ("b",)


# --- Pins ----------------------------------------------------------------------------------------


def pinned_enclosure(**changes: object) -> PlanningProblem:
    """The case that is 16 g short, with plate 12 needed and pinned to the only white spool."""
    problem = enclosure(ALL_PLATES, **changes)
    runs = tuple(replace(run, optional=False) for run in problem.runs)
    spools = tuple(replace(item, weigh_may_help=True) for item in problem.spools)

    return replace(problem, runs=runs, spools=spools, spool_pins=(SpoolPin("12", 1, "White"),))


def test_a_pin_that_changes_nothing_is_not_the_blocker() -> None:
    result = plan(pinned_enclosure())
    blocker = only_blocker(result)

    assert (blocker.kind, blocker.run_ids) == (BlockerKind.SPOOL_CAPACITY, ("12",))
    assert (blocker.spool_id, blocker.short_g) == ("White", Decimal(16))
    assert {ProposalKind.WEIGH_AGAIN, ProposalKind.LARGER_SPOOL} <= proposed(result)
    assert ProposalKind.RELEASE_PIN not in proposed(result)


def test_a_new_spool_that_moves_a_locked_pin_says_so() -> None:
    result = plan(pinned_enclosure(rules=Rules(locked=frozenset({BlockerKind.SPOOL_PIN}))))
    locked = {item.kind: item.relaxes_locked for item in result.proposals}

    assert locked[ProposalKind.LARGER_SPOOL]
    assert not locked[ProposalKind.WEIGH_AGAIN]


def test_a_pin_is_the_blocker_when_the_run_fits_without_it() -> None:
    spools = (spool("small", "Black", "50"), spool("large", "Black", "500"))
    run = simple_run("a", HOUR, grams="100")
    result = plan(small(run, spools=spools, spool_pins=(SpoolPin("a", 1, "small"),)))
    blocker = only_blocker(result)

    assert (blocker.kind, blocker.spool_id) == (BlockerKind.SPOOL_PIN, "small")
    assert blocker.short_g == 61
    assert {ProposalKind.RELEASE_PIN, ProposalKind.LARGER_SPOOL} <= proposed(result)


def test_a_pin_on_another_channel_is_not_blamed() -> None:
    spools = (spool("W", "White", "50"), spool("B", "Black", "500"))
    run = two_colours("a", ("White", 100), ("Black", 10))
    result = plan(small(run, spools=spools, spool_pins=(SpoolPin("a", 2, "B"),)))

    assert only_blocker(result).kind is BlockerKind.SPOOL_CAPACITY
    assert only_blocker(result).spool_id == "W"
