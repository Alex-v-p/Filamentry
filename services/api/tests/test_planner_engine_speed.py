"""Large searches keep a checked plan in hand and respect the work and clock limits."""

from dataclasses import replace
from itertools import count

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
    PlanningProblem,
    PlanStatus,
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


def evenings() -> PlanningProblem:
    runs = tuple(
        replace(simple_run(f"plate-{i + 1:02}", 1800 + (i * 17389 + 4271) % 54000), rank=i + 1)
        for i in range(33)
    )
    hours = replace(
        DEMO_HOURS, weekly=tuple(WeeklyWindow(day, span("18:00", "20:00")) for day in range(7))
    )

    return small(
        *runs,
        first_run_ids=tuple(run.id for run in runs[:16]),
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
        replace(run, id=f"{run.id}-{copy}", copy=copy)
        for run in sample.runs
        for copy in (1, 2, 3)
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
