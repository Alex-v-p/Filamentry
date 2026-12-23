"""The solver against plain enumeration on small random problems, and against the checker always."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from filamentry.planner.engine.calendar import to_instant, to_seconds
from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.oracle import enumerate_best
from filamentry.planner.engine.reserve import channel_need
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    ActiveRun,
    Allowances,
    BlockerKind,
    Deadline,
    Dependency,
    FitGate,
    Level,
    LoadedSlot,
    OrderPin,
    PlanningProblem,
    PlanResult,
    PlanStatus,
    Printer,
    Rules,
    Run,
    SpoolPin,
    StartPin,
    UnplacedReason,
    WeeklyWindow,
)

from .test_planner_engine_support import DEMO_HOURS, MONDAY_EVENING, simple_run, small, span, spool

HOUR = 3600
RUN_IDS = ("a", "b", "c")

FILAMENT_BLOCKERS = {
    BlockerKind.SPOOL_CAPACITY,
    BlockerKind.NO_MATCHING_SPOOL,
    BlockerKind.SPOOL_PIN,
}
FIXED_MOMENTS = {BlockerKind.HARD_DEADLINE, BlockerKind.START_PIN}

# One window in a whole week. A night in between is always needed.
SUNDAY_EVENINGS = replace(DEMO_HOURS, weekly=(WeeklyWindow(6, span("18:00", "20:00")),))

_starts = st.sampled_from(
    [
        MONDAY_EVENING,
        MONDAY_EVENING - timedelta(hours=5),
        MONDAY_EVENING + timedelta(days=4, hours=4),
    ]
)
_moments = st.builds(
    lambda days, half_hours: MONDAY_EVENING + timedelta(days=days, minutes=30 * half_hours),
    st.sampled_from([0, 0, 6, 13]),
    st.integers(min_value=0, max_value=60),
)


@st.composite
def problems(draw: st.DrawFn) -> PlanningProblem:
    """One printer, up to three runs, and a random handful of rules."""
    count = draw(st.integers(1, 3))
    ids = RUN_IDS[:count]
    slots = draw(st.integers(1, 2))
    runs = tuple(_run(draw, run_id, slots) for run_id in ids)
    amounts = st.sampled_from(["60", "101", "150", "260", None])
    spools = tuple(
        spool(f"spool-{number}", colour, draw(amounts))
        for number, colour in enumerate(["Black", "Black", "White"])
    )
    loaded = (LoadedSlot(1, "spool-1"),) if draw(st.booleans()) else ()

    problem = small(
        *runs,
        as_of=draw(_starts),
        spools=spools,
        printers=(Printer("printer", "Printer", slots, loaded=loaded),),
        hours=draw(st.sampled_from([DEMO_HOURS, DEMO_HOURS, SUNDAY_EVENINGS])),
        allowances=Allowances(
            handling_s=draw(st.sampled_from([0, 900])),
            cooling_s=draw(st.sampled_from([0, 1200])),
            loading_s=draw(st.sampled_from([0, 0, 600])),
        ),
        rules=Rules(
            no_overnight_running=draw(st.booleans()),
            no_overnight_swaps=draw(st.booleans()),
            prefer_daytime_finish=draw(st.booleans()),
            finish_tolerance_s=draw(st.sampled_from([0, 1800, 4 * HOUR])),
        ),
    )

    # Only one of the first group: two of them can contradict each other.
    order = draw(st.sampled_from(["none", "none", "gate", "order", "wait"]))
    others = draw(st.sets(st.sampled_from(["soft", "hard", "start", "spool", "active"])))

    for wish in (order, *sorted(others)):
        problem = _with_wish(draw, problem, ids, wish)

    return problem


def _run(draw: st.DrawFn, run_id: str, slots: int) -> Run:
    seconds = draw(st.sampled_from([HOUR // 2, 2 * HOUR, 3 * HOUR, 9 * HOUR, 12 * HOUR, 45_000]))
    colour, other_colour = draw(st.sampled_from([("Black", "White"), ("White", "Black")]))
    run = simple_run(
        run_id, seconds, colour=colour, grams=draw(st.sampled_from(["10", "40", "90.5"]))
    )

    if slots == 1 or not draw(st.booleans()):
        return run

    second = channel_need(2, "PETG", other_colour, Decimal(draw(st.sampled_from(["5", "50"]))))

    return replace(run, channels=(*run.channels, second))


def _with_wish(
    draw: st.DrawFn, problem: PlanningProblem, ids: tuple[str, ...], wish: str
) -> PlanningProblem:
    if wish == "gate" and len(ids) > 1:
        review = draw(st.sampled_from([0, 900]))
        gate = FitGate("gate", "Gate", ids[:1], ids[1:], review_s=review)
        return replace(problem, gates=(gate,))

    if wish in {"soft", "hard"}:
        late_ids = draw(st.sampled_from([ids[-1:], ids]))
        deadline = Deadline(wish, wish, late_ids, draw(_moments), hard=wish == "hard")
        return replace(problem, deadlines=(*problem.deadlines, deadline))

    if wish == "start":
        return replace(problem, start_pins=(StartPin(ids[-1], draw(_moments)),))

    if wish == "order" and len(ids) > 1:
        return replace(problem, order_pins=(OrderPin(tuple(reversed(ids))),))

    if wish == "spool":
        pin = SpoolPin("a", 1, draw(st.sampled_from(["spool-0", "spool-2"])))
        return replace(problem, spool_pins=(pin,))

    if wish == "active":
        active = ActiveRun(
            "now", "printer", problem.as_of + timedelta(hours=draw(st.integers(0, 9)))
        )
        return replace(problem, active=(active,))

    if wish == "wait" and len(ids) > 1:
        return replace(problem, dependencies=(Dependency(ids[-1], ids[0]),))

    return problem


def _without_fixed_moments(problem: PlanningProblem) -> PlanningProblem:
    return replace(problem, deadlines=(), start_pins=())


def _with_full_spools(problem: PlanningProblem) -> PlanningProblem:
    """As if every spool nobody weighed turned out to be large."""
    spools = tuple(
        replace(item, available_g=Decimal(5000)) if item.available_g is None else item
        for item in problem.spools
    )

    return replace(problem, spools=spools)


@given(problem=problems())
@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_the_solver_agrees_with_plain_enumeration(problem: PlanningProblem) -> None:
    result = plan(problem, with_proposals=False)
    answer = enumerate_best(problem)

    assert check_plan(problem, result) == ()

    if answer is None:
        _check_what_is_in_the_way(problem, result)
        return

    levels = {level.level: level.value for level in result.levels}

    assert result.status is PlanStatus.OPTIMAL
    assert levels.get(Level.SOFT_DEADLINES, 0) == answer.seconds_late
    assert levels.get(Level.NIGHT_FINISHES, 0) == answer.night_finishes
    assert result.fastest_finish_at == to_instant(answer.fastest_finish)
    assert result.fastest_visits == answer.fastest_visits
    assert result.totals.visits == answer.visits
    assert result.totals.last_print_finish_at == to_instant(answer.finish)
    assert result.totals.spool_loads == answer.spool_loads
    assert levels[Level.UNUSABLE_LEFTOVERS] == answer.unusable_g


def _check_what_is_in_the_way(problem: PlanningProblem, result: PlanResult) -> None:
    """The kind of blocker is right: plain enumeration does find a plan without it, or never."""
    kinds = {blocker.kind for blocker in result.blockers}
    any_time = _without_fixed_moments(problem)
    weighed = _with_full_spools(any_time)

    if not kinds:
        assert result.status is PlanStatus.FEASIBLE
        assert {item.reason for item in result.unplaced} <= {
            UnplacedReason.UNKNOWN_SPOOL_AMOUNT,
            UnplacedReason.WAITS_FOR_UNPLACED,
        }
        assert enumerate_best(weighed) is not None
        return

    assert result.status is PlanStatus.INFEASIBLE

    if enumerate_best(any_time) is not None:
        assert kinds <= FIXED_MOMENTS

    if kinds & FILAMENT_BLOCKERS:
        assert enumerate_best(weighed) is None


@given(problem=problems(), steps=st.integers(1, 60))
@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_a_small_budget_never_gives_a_wrong_answer(problem: PlanningProblem, steps: int) -> None:
    """It may find less, but what it says stays true."""
    hurried = plan(
        replace(problem, budget=replace(problem.budget, max_steps=steps)), with_proposals=False
    )
    answer = enumerate_best(problem)

    assert check_plan(problem, hurried) == ()

    if hurried.status is PlanStatus.INFEASIBLE:
        assert answer is None
    elif hurried.status is PlanStatus.OPTIMAL:
        assert answer is not None
        assert to_instant(answer.finish) == hurried.totals.last_print_finish_at


@given(
    problem=problems(),
    second_slots=st.integers(1, 2),
    busy_hours=st.one_of(st.none(), st.integers(0, 12)),
)
@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
def test_plans_for_two_printers_are_valid_and_never_worse_than_one(
    problem: PlanningProblem, second_slots: int, busy_hours: int | None
) -> None:
    second = Printer("second", "Second", second_slots)
    wider = replace(problem, printers=(*problem.printers, second))

    if busy_hours is not None:
        finish = problem.as_of + timedelta(hours=busy_hours)
        wider = replace(wider, active=(*problem.active, ActiveRun("other", "second", finish)))

    result = plan(wider, with_proposals=False)

    assert check_plan(wider, result) == ()

    alone = plan(problem, with_proposals=False)

    # Runs that all need the first printer leave nothing to choose: then one printer is exact.
    if busy_hours is not None or any(len(run.channels) <= second_slots for run in problem.runs):
        assert result.status is not PlanStatus.OPTIMAL

    if busy_hours is None and alone.status is PlanStatus.OPTIMAL:
        assert result.status is not PlanStatus.INFEASIBLE

    comparable = busy_hours is None and not problem.active and not problem.deadlines

    if comparable and alone.status is PlanStatus.OPTIMAL and result.fastest_finish_at:
        rules = problem.rules

        if not rules.prefer_daytime_finish:
            assert alone.fastest_finish_at is not None
            assert to_seconds(result.fastest_finish_at) <= to_seconds(alone.fastest_finish_at)


def test_equal_input_in_another_order_gives_the_same_plan() -> None:
    runs = [simple_run(name, 3 * HOUR, grams="20") for name in "abcd"]
    spools = [spool("one", "Black", "60"), spool("two", "Black", "60")]
    first = plan(small(*runs, spools=tuple(spools)))
    second = plan(small(*reversed(runs), spools=tuple(reversed(spools))))

    assert first == second
    assert first.totals.reserved_g == Decimal(100)
