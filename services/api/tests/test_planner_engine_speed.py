"""Large searches keep a checked plan in hand and respect the work and clock limits."""

from dataclasses import replace
from datetime import timedelta
from itertools import count
from unittest.mock import patch

from filamentry.planner.calculating.limits import (
    LIMIT_S,
    budget_for,
    nights_budget,
    preview_budget,
)
from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.material import Fit
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.solver import plan
from filamentry.planner.engine.types import (
    AcceptedPlace,
    Allowances,
    Budget,
    Deadline,
    Dependency,
    Level,
    PlacePin,
    PlanningProblem,
    PlanStatus,
    Rules,
    UnplacedReason,
    WeeklyWindow,
)

from .test_planner_engine_support import (
    DEMO_HOURS,
    enclosure,
    local,
    simple_run,
    small,
    span,
)


def evenings(plates: int = 33) -> PlanningProblem:
    runs = tuple(
        replace(simple_run(f"plate-{i + 1:02}", 1800 + (i * 17389 + 4271) % 54000), rank=i + 1)
        for i in range(plates)
    )
    hours = replace(
        DEMO_HOURS, weekly=tuple(WeeklyWindow(day, span("18:00", "20:00")) for day in range(7))
    )

    return small(
        *runs,
        first_run_ids=tuple(run.id for run in runs[: plates // 2]),
        hours=hours,
        allowances=Allowances(swap_before_every_start=True),
        budget=Budget(),
    )


def test_evening_search_stays_in_budget_and_matches_the_old_finish() -> None:
    problem = evenings()
    result = plan(problem)

    assert len(result.planned) == 33
    assert check_plan(problem, result) == ()
    # Screening and retry checks have separate, small shares.
    assert result.steps < problem.budget.max_steps + 2_000
    assert result.totals.last_print_finish_at is not None
    assert result.totals.last_print_finish_at <= local("2026-02-10 20:11:03")
    assert result == plan(replace(problem, runs=problem.runs[::-1]))


def test_clock_stops_improvement_without_losing_the_first_plan() -> None:
    problem = replace(evenings(), budget=Budget(time_limit_s=1))
    ticks = count()
    result = plan(problem, clock=lambda: float(next(ticks) >= 12))

    assert result.stopped_by_clock
    assert result.budget_exhausted
    assert result.status is PlanStatus.FEASIBLE
    assert len(result.planned) == 33
    assert check_plan(problem, result) == ()
    assert result.steps < 30_000


def test_only_definite_filament_answers_can_be_reused() -> None:
    prepared = Prepared(evenings())
    ids = list(prepared.runs)
    assert prepared.fit(ids, Meter(1)) is Fit.UNDECIDED
    assert prepared.fit(ids, Meter(100)) is Fit.FITS
    assert prepared.fit(reversed(ids), Meter(1)) is Fit.FITS

    empty = replace(prepared.spools[0], available_g=None)
    changed = prepared.changed_to(replace(prepared.problem, spools=(empty,)))
    assert changed.fit(ids, Meter(100)) is Fit.IMPOSSIBLE


def test_normal_calculations_leave_time_to_return_the_answer() -> None:
    for budget, plans in (
        (budget_for(LIMIT_S), 1),
        (nights_budget(LIMIT_S), 3),
        (preview_budget(), 1),
    ):
        assert budget.time_limit_s is not None
        assert 0 < budget.time_limit_s * plans < 5


def test_tiny_search_still_finishes_a_path_and_considers_the_accepted_order() -> None:
    problem = evenings()
    previous = plan(problem)
    accepted = tuple(AcceptedPlace(run.run_id, run.position) for run in previous.planned)
    hurried = replace(problem, accepted=accepted, budget=Budget(max_steps=1000))
    result = plan(hurried)

    assert len(result.planned) == len(problem.runs)
    assert result.totals.last_print_finish_at == previous.totals.last_print_finish_at
    assert [run.run_id for run in result.planned] == [run.run_id for run in previous.planned]
    assert check_plan(hurried, result) == ()


def test_repeated_enclosure_keeps_the_old_visits_and_loads() -> None:
    sample = enclosure()
    runs = tuple(
        replace(run, id=f"{run.id}-{copy}", copy=copy) for run in sample.runs for copy in (1, 2, 3)
    )
    spools = tuple(
        replace(spool, id=f"{spool.id}-{copy}") for spool in sample.spools for copy in (1, 2, 3)
    )
    problem = replace(sample, runs=runs, spools=spools, gates=())
    result = plan(problem)

    assert len(result.planned) == 33
    assert check_plan(problem, result) == ()
    assert result.totals.last_print_finish_at is not None
    assert result.totals.last_print_finish_at <= local("2026-01-23 20:24:51")
    assert result.totals.visits is not None and result.totals.visits <= 16
    assert result.totals.spool_loads <= 16


def test_later_searches_can_improve_the_fastest_known_finish() -> None:
    problem = replace(evenings(), hours=DEMO_HOURS, first_run_ids=())
    result = plan(problem)

    assert result.totals.last_print_finish_at is not None
    assert result.fastest_finish_at is not None
    later = (result.totals.last_print_finish_at - result.fastest_finish_at).total_seconds()
    assert 0 <= later <= problem.rules.finish_tolerance_s
    if later:
        assert result.totals.visits is not None and result.fastest_visits is not None
        assert result.totals.visits < result.fastest_visits


def mixed(plates: int) -> PlanningProblem:
    return replace(evenings(plates), hours=DEMO_HOURS, first_run_ids=())


def test_pinned_second_plate_keeps_its_prerequisite_first() -> None:
    problem = replace(
        evenings(60),
        place_pins=(PlacePin("plate-23", 2),),
        dependencies=(Dependency("plate-22", "plate-23"),),
    )
    result = plan(problem)

    assert len(result.planned) == 60
    assert [run.run_id for run in result.planned[:2]] == ["plate-22", "plate-23"]
    assert check_plan(problem, result) == ()


def test_timeout_after_two_complete_orders_keeps_a_plan() -> None:
    problem = replace(mixed(8), budget=Budget(time_limit_s=1))
    ticks = count()
    # Read the clock on each step. The first 1016 starts lead to the final layer.
    with patch("filamentry.planner.engine.meter._STEPS_BETWEEN_CLOCK_READS", 1):
        result = plan(problem, clock=lambda: float(next(ticks) >= 1037))

    assert result.stopped_by_clock
    assert result.status is PlanStatus.FEASIBLE
    assert len(result.planned) == 8
    assert check_plan(problem, result) == ()


def due_tomorrow(problem: PlanningProblem, plates: int) -> Deadline:
    ids = tuple(run.id for run in problem.runs[:plates])
    return Deadline(
        "due", "Due", ids, problem.as_of + timedelta(days=1), hard=False, at_finish=True
    )


def test_timeout_reconsidering_an_optional_plate_keeps_the_complete_plan() -> None:
    base = mixed(16)
    problem = replace(
        base,
        runs=(*base.runs[:-1], replace(base.runs[-1], optional=True)),
        deadlines=(due_tomorrow(base, 15),),
        budget=Budget(time_limit_s=1),
    )
    ticks = count()
    result = plan(problem, clock=lambda: float(next(ticks) >= 12))

    assert result.stopped_by_clock
    assert result.status is PlanStatus.FEASIBLE
    assert len(result.planned) == 16
    assert result.unplaced == ()
    assert check_plan(problem, result) == ()


def test_visits_search_can_improve_a_soft_deadline() -> None:
    base = mixed(16)
    problem = replace(base, deadlines=(due_tomorrow(base, 4),))
    result = plan(problem)
    late = next(item.value for item in result.levels if item.level is Level.SOFT_DEADLINES)

    assert len(result.planned) == 16
    assert check_plan(problem, result) == ()
    assert isinstance(late, int) and late <= 41388
    assert result.totals.visits is not None and result.totals.visits <= 10


def test_details_cannot_trade_an_earlier_finish_for_plate_order() -> None:
    problem = replace(mixed(25), rules=Rules(prefer_daytime_finish=True))
    result = plan(problem)

    assert len(result.planned) == 25
    assert check_plan(problem, result) == ()
    assert next(item.value for item in result.levels if item.level is Level.NIGHT_FINISHES) == 0
    assert result.totals.visits == 15
    assert result.totals.last_print_finish_at is not None
    assert result.totals.last_print_finish_at <= local("2026-01-21 20:11:10")
    assert result.fastest_finish_at == result.totals.last_print_finish_at


def test_timeout_during_improvement_keeps_the_accepted_order() -> None:
    base = mixed(33)
    previous = plan(base)
    accepted = tuple(AcceptedPlace(run.run_id, run.position) for run in previous.planned)
    problem = replace(base, accepted=accepted, budget=Budget(time_limit_s=1))
    ticks = count()
    result = plan(problem, clock=lambda: float(next(ticks) >= 12))

    assert result.stopped_by_clock
    assert check_plan(problem, result) == ()
    assert result.totals == previous.totals
    assert result.planned == previous.planned


def test_fixed_places_can_wait_until_saturday_to_save_a_visit() -> None:
    runs = tuple(
        replace(simple_run(str(i), 9 * 3600 if i == 2 else 60), no_overnight_running=i == 2)
        for i in range(1, 14)
    )
    hours = replace(
        DEMO_HOURS,
        weekly=tuple(
            WeeklyWindow(day, span("18:00" if day < 5 else "09:00", "23:00")) for day in range(7)
        ),
    )
    problem = small(
        *runs,
        hours=hours,
        allowances=Allowances(swap_before_every_start=True),
        place_pins=tuple(PlacePin(run.id, int(run.id)) for run in runs),
    )
    result = plan(problem)

    assert check_plan(problem, result) == ()
    assert len(result.planned) == 13
    assert result.totals.visits == 1
    assert result.planned[0].start_at == local("2026-01-17 09:15")
    assert result.fastest_finish_at is not None
    assert result.totals.last_print_finish_at == result.fastest_finish_at + timedelta(minutes=16)


def test_details_prefer_an_earlier_finish_to_lower_plate_numbers() -> None:
    problem = replace(mixed(18), budget=Budget(max_steps=12_000))
    result = plan(problem)

    assert len(result.planned) == 18
    assert check_plan(problem, result) == ()
    assert result.totals.visits == 11
    assert result.totals.last_print_finish_at is not None
    assert result.totals.last_print_finish_at <= local("2026-01-18 20:51:23")


def test_timeout_must_not_drop_an_optional_plate_without_improving_lateness() -> None:
    base = mixed(16)
    problem = replace(
        base,
        runs=(*base.runs[:-1], replace(base.runs[-1], optional=True)),
        deadlines=(due_tomorrow(base, 15),),
        budget=Budget(max_steps=18_000, time_limit_s=1),
    )
    ticks = count()
    result = plan(problem, clock=lambda: float(next(ticks) >= 21))

    assert result.stopped_by_clock
    assert check_plan(problem, result) == ()
    assert (
        next(item.value for item in result.levels if item.level is Level.SOFT_DEADLINES) == 352755
    )
    assert len(result.planned) == 16


def test_only_optional_plates_keep_the_most_that_meet_the_deadline() -> None:
    ids = ("a", "b", "c", "d")
    runs = tuple(
        replace(simple_run(name, 3600), optional=True, rank=rank)
        for rank, name in enumerate(ids)
    )
    due = Deadline("due", "Due", ids, local("2026-01-12 20:00"), hard=False)
    problem = small(*runs, deadlines=(due,), rules=Rules(fewer_loads=False, avoid_leftovers=False))
    result = plan(problem, with_proposals=False)

    assert check_plan(problem, result) == ()
    assert [run.run_id for run in result.planned] == ["a"]
    assert {run.run_id for run in result.unplaced} == {"b", "c", "d"}
    assert all(run.reason is UnplacedReason.OPTIONAL_NO_TIME for run in result.unplaced)
    assert result.status is PlanStatus.OPTIMAL
