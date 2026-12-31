"""The rules of the planner page against plain enumeration: turns, wishes, and what to leave out."""

from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from filamentry.planner.engine.calendar import to_instant
from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.oracle import OracleAnswer, enumerate_best
from filamentry.planner.engine.oracle_choice import choose_and_enumerate
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    AcceptedPlace,
    ActiveRun,
    Allowances,
    Deadline,
    Dependency,
    FitGate,
    HeldLine,
    Level,
    PlacePin,
    PlanningProblem,
    PlanResult,
    PlanStatus,
    Printer,
    Rules,
    Run,
    UnplacedReason,
)

from .test_planner_engine_support import (
    MONDAY_EVENING,
    local,
    planned_ids,
    simple_run,
    small,
    spool,
)

HOUR = 3600
IDS = ("a", "b", "c")
FRIDAY_NIGHT = "2026-01-16 22:15"
SLOW = [HealthCheck.too_slow]


# Up to a day ahead: the enumeration looks no further than the next few windows.
_moments = st.integers(0, 48).map(lambda half_hours: timedelta(minutes=30 * half_hours))


@st.composite
def problems_with_turns(draw: st.DrawFn) -> PlanningProblem:
    """Three runs that nearly always fit, with one to three rules about order and spools."""
    as_of = draw(
        st.sampled_from([MONDAY_EVENING, MONDAY_EVENING - timedelta(hours=3), local(FRIDAY_NIGHT)])
    )
    problem = small(
        *(_run(draw, run_id) for run_id in IDS),
        as_of=as_of,
        spools=(spool("one", "Black", "95"), spool("two", "Black", "160")),
        printers=(Printer("printer", "Printer", draw(st.integers(1, 2))),),
        allowances=Allowances(
            handling_s=draw(st.sampled_from([900, 900, 3600])),
            loading_s=draw(st.sampled_from([0, 0, 600])),
            swap_before_every_start=draw(st.booleans()),
        ),
        rules=Rules(
            no_overnight_running=draw(st.sampled_from([False, False, True])),
            no_overnight_swaps=draw(st.booleans()),
            prefer_daytime_finish=draw(st.booleans()),
            finish_tolerance_s=draw(st.sampled_from([0, 1800, 4 * HOUR])),
            fewer_loads=draw(st.booleans()),
            avoid_leftovers=draw(st.booleans()),
            leftovers_first=draw(st.booleans()),
        ),
    )
    wishes = st.sampled_from(sorted(_WISHES))

    for wish in sorted(draw(st.sets(wishes, min_size=1, max_size=4))):
        problem = _WISHES[wish](draw, problem)

    return problem


def _run(draw: st.DrawFn, run_id: str) -> Run:
    seconds = draw(st.sampled_from([HOUR, 2 * HOUR, 3 * HOUR, 9 * HOUR, 12 * HOUR, 45_000]))
    run = simple_run(run_id, seconds, grams=draw(st.sampled_from(["10", "25", "40"])))

    return replace(run, no_overnight_running=draw(st.sampled_from([None, None, True, False])))


def _changed(problem: PlanningProblem, run_id: str, **changes: object) -> PlanningProblem:
    runs = tuple(
        replace(run, **changes) if run.id == run_id else run  # type: ignore[arg-type]
        for run in problem.runs
    )

    return replace(problem, runs=runs)


def _with_ranks(draw: st.DrawFn, problem: PlanningProblem) -> PlanningProblem:
    for run_id, rank in zip(IDS, draw(st.permutations(range(3))), strict=True):
        problem = _changed(problem, run_id, rank=rank)

    return problem


def _with_a_late_slice(draw: st.DrawFn, problem: PlanningProblem) -> PlanningProblem:
    ready_at = problem.as_of + draw(_moments)
    run_id = draw(st.sampled_from(IDS))

    return _changed(problem, run_id, waits_for_slice=True, not_before=ready_at)


def _with_places(draw: st.DrawFn, problem: PlanningProblem) -> PlanningProblem:
    pinned = draw(st.lists(st.sampled_from(IDS), min_size=1, max_size=2, unique=True))
    places = draw(st.permutations([1, 2, 3, 5]))
    pins = tuple(PlacePin(run_id, place) for run_id, place in zip(pinned, places, strict=False))

    return replace(problem, place_pins=pins)


def _with_first_ones(draw: st.DrawFn, problem: PlanningProblem) -> PlanningProblem:
    first = draw(st.lists(st.sampled_from(IDS), min_size=1, max_size=2, unique=True))

    return replace(problem, first_run_ids=tuple(first))


def _with_a_swap(draw: st.DrawFn, problem: PlanningProblem) -> PlanningProblem:
    [printer] = problem.printers

    return replace(problem, printers=(replace(printer, swap_before_first=True),))


def _with_a_running_print(draw: st.DrawFn, problem: PlanningProblem) -> PlanningProblem:
    return replace(problem, active=(ActiveRun("now", "printer", problem.as_of + draw(_moments)),))


def _with_a_deadline(draw: st.DrawFn, problem: PlanningProblem) -> PlanningProblem:
    run_ids = draw(st.sampled_from([("a",), ("b", "c"), IDS]))
    due = problem.as_of + draw(_moments)
    deadline = Deadline("due", "Due", run_ids, due, hard=False, at_finish=draw(st.booleans()))

    return replace(problem, deadlines=(deadline,))


def _with_something_to_wait_for(draw: st.DrawFn, problem: PlanningProblem) -> PlanningProblem:
    if draw(st.booleans()):
        return replace(problem, dependencies=(Dependency("b", "a"),))

    review = 0 if problem.allowances.swap_before_every_start else 900

    return replace(problem, gates=(FitGate("fit", "Fit", ("a",), ("b",), review_s=review),))


def _with_a_spool_in_use(draw: st.DrawFn, problem: PlanningProblem) -> PlanningProblem:
    one, two = problem.spools
    held = tuple(
        HeldLine(run_id, 1, Decimal(draw(st.sampled_from(["13", "14", "30", "47"]))))
        for run_id in IDS
        if draw(st.booleans())
    )
    in_use = replace(two, new_g=Decimal(draw(st.sampled_from(["0", "30"]))), held=held)

    return replace(problem, spools=(one, in_use))


def _with_an_accepted_plan(draw: st.DrawFn, problem: PlanningProblem) -> PlanningProblem:
    return replace(problem, accepted=_accepted(draw))


type _Wish = Callable[[st.DrawFn, PlanningProblem], PlanningProblem]

_WISHES: dict[str, _Wish] = {
    "accepted": _with_an_accepted_plan,
    "deadline": _with_a_deadline,
    "first": _with_first_ones,
    "in use": _with_a_spool_in_use,
    "place": _with_places,
    "ranks": _with_ranks,
    "running": _with_a_running_print,
    "slice": _with_a_late_slice,
    "swap": _with_a_swap,
    "wait": _with_something_to_wait_for,
}


def _accepted(draw: st.DrawFn) -> tuple[AcceptedPlace, ...]:
    order = draw(st.permutations(IDS))

    return tuple(
        AcceptedPlace(run_id, place, ((1, draw(st.sampled_from(["one", "two"]))),))
        for place, run_id in enumerate(order, start=1)
    )


def assert_as_good_as(result: PlanResult, answer: OracleAnswer, problem: PlanningProblem) -> None:
    levels = {level.level: level.value for level in result.levels}
    ranks = {run.id: run.rank for run in problem.runs}

    assert levels.get(Level.SOFT_DEADLINES, 0) == answer.seconds_late
    assert levels.get(Level.NIGHT_FINISHES, 0) == answer.night_finishes
    assert result.fastest_finish_at == to_instant(answer.fastest_finish)
    assert result.totals.visits == answer.visits
    assert result.totals.last_print_finish_at == to_instant(answer.finish)
    assert levels.get(Level.SPOOL_LOADS, 0) == answer.spool_loads
    assert levels.get(Level.UNUSABLE_LEFTOVERS, 0) == answer.leftovers
    assert levels.get(Level.MOVED_PLACES, 0) == answer.moved_places
    assert levels.get(Level.MOVED_SPOOLS, 0) == answer.moved_spools
    assert tuple(ranks[run.run_id] for run in result.planned) == answer.order


@given(problem=problems_with_turns())
@settings(max_examples=80, deadline=None, suppress_health_check=SLOW)
def test_the_rules_of_the_page_agree_with_plain_enumeration(problem: PlanningProblem) -> None:
    result = plan(problem, with_proposals=False)
    answer = enumerate_best(problem)

    assert check_plan(problem, result) == ()

    if answer is None:
        assert planned_ids(result) != {run.id for run in problem.runs}
        return

    assert result.status is PlanStatus.OPTIMAL
    assert_as_good_as(result, answer, problem)


@st.composite
def problems_with_an_accepted_plan(draw: st.DrawFn) -> PlanningProblem:
    """Three spools that often end nearly empty, and a plan that already divides the runs."""
    amounts = st.sampled_from(["60", "75", "95", "120", "160"])
    names = ("one", "two", "three")
    accepted = tuple(
        AcceptedPlace(run_id, place, ((1, draw(st.sampled_from(names))),))
        for place, run_id in enumerate(draw(st.permutations(IDS)), start=1)
    )

    return small(
        *(_run(draw, run_id) for run_id in IDS),
        spools=tuple(spool(name, "Black", draw(amounts)) for name in names),
        printers=(Printer("printer", "Printer", draw(st.integers(1, 2))),),
        allowances=Allowances(loading_s=draw(st.sampled_from([0, 0, 600]))),
        accepted=accepted,
        rules=Rules(
            fewer_loads=draw(st.booleans()),
            avoid_leftovers=True,
            leftovers_first=draw(st.booleans()),
        ),
    )


@given(problem=problems_with_an_accepted_plan())
@settings(max_examples=80, deadline=None, suppress_health_check=SLOW)
def test_leftovers_against_the_accepted_plan_agree_with_enumeration(
    problem: PlanningProblem,
) -> None:
    result = plan(problem, with_proposals=False)
    answer = enumerate_best(problem)

    assert check_plan(problem, result) == ()
    assert answer is not None
    assert result.status is PlanStatus.OPTIMAL
    assert_as_good_as(result, answer, problem)


@st.composite
def problems_with_too_much(draw: st.DrawFn) -> PlanningProblem:
    """Four runs, some optional, that seldom all fit: on the spools or before the deadline."""
    ids = "abcd"
    ranks = draw(st.permutations(range(4)))
    runs = tuple(
        replace(
            simple_run(
                run_id,
                draw(st.sampled_from([HOUR, 3 * HOUR, 9 * HOUR, 12 * HOUR])),
                grams=draw(st.sampled_from(["10", "25", "40"])),
            ),
            rank=rank,
            optional=draw(st.booleans()),
        )
        for run_id, rank in zip(ids, ranks, strict=True)
    )
    amounts = st.sampled_from(["30", "60", "95", "400"])
    held = tuple(HeldLine(run_id, 1, Decimal(47)) for run_id in ids if draw(st.booleans()))
    spools = (
        spool("one", "Black", draw(amounts)),
        replace(
            spool("two", "Black", draw(amounts)),
            new_g=draw(st.sampled_from([None, Decimal(0), Decimal(20)])),
            held=held,
        ),
    )
    due = Deadline(
        "due",
        "Due",
        tuple(draw(st.sampled_from(["abcd", "ab", "d"]))),
        MONDAY_EVENING + timedelta(hours=draw(st.integers(2, 60))),
        hard=False,
        at_finish=draw(st.booleans()),
    )
    waits = (Dependency("b", "a"),) if draw(st.booleans()) else ()

    return small(
        *runs,
        spools=spools,
        deadlines=(due,) if draw(st.booleans()) else (),
        dependencies=waits,
        rules=Rules(fewer_loads=False, avoid_leftovers=False),
    )


@given(problem=problems_with_too_much())
@settings(max_examples=120, deadline=None, suppress_health_check=SLOW)
def test_what_is_left_out_agrees_with_plain_enumeration(problem: PlanningProblem) -> None:
    result = plan(problem, with_proposals=False)
    best = choose_and_enumerate(problem)
    levels = {level.level: level for level in result.levels}

    assert check_plan(problem, result) == ()
    assert planned_ids(result) == best.run_ids

    if best.answer is not None:
        assert levels[Level.NEEDED_PLANNED].proven
        assert result.totals.last_print_finish_at == to_instant(best.answer.finish)
        assert result.totals.visits == best.answer.visits

    if not result.blockers and {item.reason for item in result.unplaced} <= {
        UnplacedReason.OPTIONAL_NO_TIME
    }:
        assert result.status is PlanStatus.OPTIMAL
