"""What the owner could change: solved again, with the difference, and never applied."""

from dataclasses import replace
from decimal import Decimal

from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    BlockerKind,
    Budget,
    PlanningProblem,
    PlanResult,
    PlanStatus,
    Proposal,
    ProposalKind,
    Rules,
    Spool,
    SpoolPin,
)

from .test_planner_engine_support import (
    ALL_PLATES,
    MAIN_PLATES,
    enclosure,
    enclosure_spools,
    local_text,
    outcome_of,
    planned_ids,
    simple_run,
    small,
    spool,
)

HOUR = 3600


def proposal(result: PlanResult, kind: ProposalKind) -> Proposal:
    [found] = [item for item in result.proposals if item.kind is kind]

    return found


def with_white(**changes: object) -> tuple[Spool, ...]:
    return tuple(
        replace(item, **changes) if item.id == "White" else item  # type: ignore[arg-type]
        for item in enclosure_spools()
    )


def test_sixteen_grams_short_has_four_ways_out() -> None:
    result = plan(enclosure(ALL_PLATES, spools=with_white(weigh_may_help=True)))

    left_out = proposal(result, ProposalKind.LEAVE_OUT_OPTIONAL)
    assert left_out.run_ids == ("12",)
    assert outcome_of(left_out).finish_delta_s == 0
    assert outcome_of(left_out).added_run_ids == ()

    weigh = proposal(result, ProposalKind.WEIGH_AGAIN)
    assert (weigh.run_ids, weigh.spool_id, weigh.minimum_g) == (("12",), "White", Decimal(600))
    assert weigh.needs_weigh_in
    assert outcome_of(weigh).added_run_ids == ("12",)

    larger = proposal(result, ProposalKind.LARGER_SPOOL)
    assert (larger.colour, larger.minimum_g) == ("White", Decimal(35))
    assert outcome_of(larger).status is PlanStatus.OPTIMAL
    assert outcome_of(larger).added_run_ids == ("12",)
    assert outcome_of(larger).reserved_delta_g == 35
    assert local_text(outcome_of(larger).last_print_finish_at) == "Fri 16 Jan 23:38:20"
    assert outcome_of(larger).finish_delta_s == 10_150

    # The nut holder is one small plate: nothing to gain by proposing the colour of another one.
    assert proposal(result, ProposalKind.OTHER_COLOUR).run_ids == ("12",)
    assert planned_ids(result) == set(MAIN_PLATES)


def test_the_frame_needs_a_spool_of_314_g() -> None:
    whites = (spool("White 1", "White", "292"), spool("White 2", "White", "292"))
    problem = enclosure(spools=(*enclosure_spools()[:4], *whites))

    larger = proposal(plan(problem), ProposalKind.LARGER_SPOOL)
    assert (larger.run_ids, larger.minimum_g) == (("04",), Decimal(314))

    in_one_piece = tuple(replace(run, pieces=1) if run.id == "04" else run for run in problem.runs)
    kinds = {item.kind for item in plan(replace(problem, runs=in_one_piece)).proposals}
    assert ProposalKind.SPLIT_PLATE not in kinds


def test_splitting_a_plate_keeps_what_waits_for_it() -> None:
    long_run = replace(simple_run("a", 20 * HOUR, grams="100"), pieces=4)
    result = plan(small(long_run, rules=Rules(no_overnight_running=True)))
    split = proposal(result, ProposalKind.SPLIT_PLATE)

    assert split.parts == 2
    assert split.rough
    assert split.needs_new_slice
    assert outcome_of(split).added_run_ids == ("a/1", "a/2")
    assert outcome_of(split).reserved_g == Decimal(114)  # a margin for each plate


def test_a_pin_in_the_way_can_be_released() -> None:
    spools = (spool("large", "Black", "100"), spool("small", "Black", "30"))
    runs = (simple_run("a", HOUR, grams="80"), simple_run("b", HOUR, grams="20"))
    pinned: PlanningProblem = small(
        *runs,
        spools=spools,
        spool_pins=(SpoolPin("b", 1, "large"),),
        rules=Rules(locked=frozenset({BlockerKind.SPOOL_PIN})),
    )
    result = plan(pinned)
    release = proposal(result, ProposalKind.RELEASE_PIN)

    assert result.status is PlanStatus.INFEASIBLE
    assert release.run_ids == ("b",)
    assert release.relaxes_locked
    assert outcome_of(release).status is PlanStatus.OPTIMAL


def test_leaving_out_a_test_print_is_never_proposed() -> None:
    """Its gate would open without a test."""
    problem = enclosure(ALL_PLATES, spools=enclosure_spools()[:4])
    runs = tuple(
        replace(run, optional=True) if run.id in {"02", "12"} else run for run in problem.runs
    )
    result = plan(replace(problem, runs=runs))

    assert result.status is PlanStatus.INFEASIBLE
    assert all(
        item.run_ids != ("02",)
        for item in result.proposals
        if item.kind is ProposalKind.LEAVE_OUT_OPTIONAL
    )


def test_a_plan_that_works_needs_no_proposals() -> None:
    assert plan(enclosure()).proposals == ()


def test_two_optional_plates_go_before_one_that_is_needed() -> None:
    needed = simple_run("needed", HOUR, grams="50")  # reserves 57 g
    extras = [
        replace(simple_run(name, HOUR, grams="30"), optional=True)  # reserves 36 g each
        for name in ("extra-1", "extra-2")
    ]
    result = plan(small(needed, *extras, spools=(spool("one", "Black", "80"),)))

    assert planned_ids(result) == {"needed"}
    assert proposal(result, ProposalKind.LEAVE_OUT_OPTIONAL).run_ids == ("extra-1", "extra-2")


# --- The three on the page -----------------------------------------------------------------------


def with_less_white(grams: str, **budget: int) -> PlanningProblem:
    """The needed plates of the enclosure, with less white than they reserve."""
    return enclosure(
        spools=with_white(weigh_may_help=True, available_g=Decimal(grams)),
        budget=Budget(**budget),
    )


def test_a_large_shortage_is_not_solved_by_weighing() -> None:
    """The frame lacks more than the whole spool holds. Another plate lacks a few grams."""
    result = plan(with_less_white("150"))
    weigh = proposal(result, ProposalKind.WEIGH_AGAIN)

    assert "04" in {run_id for blocker in result.blockers for run_id in blocker.run_ids}
    assert weigh.run_ids != ("04",)
    assert weigh.minimum_g is not None
    assert weigh.minimum_g < Decimal(165)


def test_weighing_is_offered_once_per_spool() -> None:
    """Two plates are short on the same spool, each by a little."""
    runs = (simple_run("a", HOUR, grams="90"), simple_run("b", HOUR, grams="91"))
    nearly = replace(spool("one", "Black", "95"), weigh_may_help=True)
    result = plan(small(*runs, spools=(nearly,)))
    weigh = [item for item in result.proposals if item.kind is ProposalKind.WEIGH_AGAIN]

    assert len(result.blockers) == 2
    assert len(weigh) == 1


def test_printing_the_rest_first_is_one_of_the_three() -> None:
    proposals = plan(with_less_white("150", most_proposals=3)).proposals

    assert len(proposals) == 3
    assert proposals[-1].kind is ProposalKind.PRINT_REST_FIRST
    assert len({item.kind for item in proposals}) > 1


def test_printing_the_rest_first_needs_no_budget() -> None:
    result = plan(with_less_white("150", most_proposals=3, max_steps=50))

    assert proposal(result, ProposalKind.PRINT_REST_FIRST).outcome is not None
