"""The entry point: ``plan(problem)`` gives the best plan it can find, or says what is in the way.

1. Leave out runs that cannot be planned: missing facts, failed tests, not enough filament.
2. Find order, times and spools for the rest, level by level.
3. When the rest is proven not to fit in time, name the rule of the owner that blocks it.
4. Check the outcome with the independent checker, and work out what the owner could change.
"""

from dataclasses import replace

from filamentry.planner.engine.assemble import Assembler
from filamentry.planner.engine.calendar import to_instant
from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.explain import level_results, retry_risks, win_reasons
from filamentry.planner.engine.filament_screening import short_beside_plan
from filamentry.planner.engine.meter import Meter, MonotonicClock
from filamentry.planner.engine.one_printer import Schedule
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.proposals import find_proposals
from filamentry.planner.engine.results import UNDECIDED_REASONS
from filamentry.planner.engine.scheduling import schedule_runs
from filamentry.planner.engine.screening import screen
from filamentry.planner.engine.selection import Selection
from filamentry.planner.engine.types import (
    LevelResult,
    PlanningProblem,
    PlanResult,
    PlanStatus,
    Unplaced,
    UnplacedReason,
)


class InvalidPlanError(RuntimeError):
    """The solver made a plan that breaks a hard constraint: a defect, never shown as a plan."""


def plan(
    problem: PlanningProblem,
    *,
    clock: MonotonicClock | None = None,
    with_proposals: bool = True,
) -> PlanResult:
    """Pure and repeatable. Pass ``clock`` (``time.monotonic``) to apply the time limit too."""
    limit = problem.budget.time_limit_s
    stop_at = None if clock is None or limit is None else clock() + limit
    meter = Meter(problem.budget.max_steps, clock=clock, stop_at=stop_at)

    prepared = Prepared(problem)
    result = solve(prepared, meter)

    if with_proposals and result.status is PlanStatus.INFEASIBLE:
        result = replace(result, proposals=find_proposals(prepared, result, solve, meter))

    return replace(result, steps=meter.tally.steps, stopped_by_clock=meter.tally.stopped_by_clock)


def solve(prepared: Prepared, meter: Meter) -> PlanResult:
    """One plan, without proposals."""
    selection = screen(prepared, meter.aside(meter.max_steps // 3))
    schedule = schedule_runs(prepared, selection, meter)
    result = _result(prepared, selection, schedule, meter)
    violations = check_plan(prepared.problem, result, prepared.calendar)

    if violations:
        raise InvalidPlanError(f"the plan breaks {[item.kind.value for item in violations]}")

    return result


def _result(
    prepared: Prepared, selection: Selection, schedule: Schedule, meter: Meter
) -> PlanResult:
    best = schedule.best
    draft = None if best is None else best.draft
    assembler = Assembler(prepared, draft)
    spools = assembler.spools()
    unplaced = tuple(
        replace(item, short_beside_plan=short_beside_plan(prepared, spools, item))
        for item in _with_the_rest(selection, schedule)
    )
    ran_out = any(item.reason is UnplacedReason.OUT_OF_TIME for item in unplaced)
    has_soft_deadline = _has_soft_deadline(prepared, selection.run_ids)
    has_clock_times = assembler.has_clock_times

    levels = level_results(prepared, schedule, has_soft_deadline, has_clock_times)
    knows_fastest = assembler.has_all_times and schedule.fastest_finish is not None

    return PlanResult(
        status=_status(selection, unplaced, levels),
        levels=levels,
        planned=assembler.planned,
        removals=assembler.removals(),
        visits=assembler.visits(),
        spools=spools,
        totals=assembler.totals(),
        unplaced=unplaced,
        blockers=tuple(selection.blockers),
        reasons=win_reasons(prepared, schedule, has_soft_deadline) if knows_fastest else (),
        retry_risks=retry_risks(prepared, draft, meter),
        proposals=(),
        fastest_finish_at=to_instant(schedule.fastest_finish or 0) if knows_fastest else None,
        fastest_visits=schedule.fastest_visits if knows_fastest else None,
        has_clock_times=has_clock_times,
        budget_exhausted=meter.exhausted or ran_out,
        unknown_spool_ids=prepared.unknown_spool_ids,
        horizon_end_at=to_instant(prepared.calendar.horizon_end),
        undated_run_ids=(
            () if draft is None else tuple(sorted(item.run_id for item in draft.undated))
        ),
    )


def _with_the_rest(selection: Selection, schedule: Schedule) -> tuple[Unplaced, ...]:
    """Every run is accounted for, also when no plan was found for the selected ones."""
    unplaced = dict(selection.unplaced)

    if schedule.best is None:
        reason = UnplacedReason.BLOCKED if schedule.impossible else schedule.why_none
        unplaced |= {run_id: Unplaced(run_id, reason) for run_id in selection.run_ids}

    return tuple(unplaced[run_id] for run_id in sorted(unplaced))


def _status(
    selection: Selection, unplaced: tuple[Unplaced, ...], levels: tuple[LevelResult, ...]
) -> PlanStatus:
    if selection.blockers:
        return PlanStatus.INFEASIBLE

    is_undecided = any(item.reason in UNDECIDED_REASONS for item in unplaced)

    if is_undecided and not levels:
        return PlanStatus.TIMED_OUT

    # The ranking itself leaves out an optional run without time. That is part of the best plan.
    lacks_something = any(item.reason is not UnplacedReason.OPTIONAL_NO_TIME for item in unplaced)

    if lacks_something or not all(level.proven for level in levels):
        return PlanStatus.FEASIBLE

    return PlanStatus.OPTIMAL


def _has_soft_deadline(prepared: Prepared, run_ids: set[str]) -> bool:
    concerned = run_ids | set(prepared.active)

    return any(
        not deadline.hard and concerned & set(deadline.run_ids)
        for deadline in prepared.problem.deadlines
    )
