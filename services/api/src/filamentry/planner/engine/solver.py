"""The entry point: ``plan(problem)`` gives the best plan it can find, or says what is in the way.

1. Leave out runs that cannot be planned: missing facts, failed tests, not enough filament.
2. Find order, times and spools for the rest, level by level.
3. When the rest is proven not to fit in time, name the deadline or start time that blocks it.
4. Check the outcome with the independent checker, and work out what the owner could change.
"""

from collections.abc import Iterable
from dataclasses import replace

from filamentry.planner.engine.assemble import Assembler
from filamentry.planner.engine.calendar import to_instant
from filamentry.planner.engine.checker import check_plan
from filamentry.planner.engine.explain import level_results, retry_risks, win_reasons
from filamentry.planner.engine.meter import Meter, MonotonicClock
from filamentry.planner.engine.one_printer import OnePrinter, Schedule
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.printer_limits import certain_blockers, spread_over_printers
from filamentry.planner.engine.proposals import find_proposals
from filamentry.planner.engine.results import UNDECIDED_REASONS
from filamentry.planner.engine.screening import screen
from filamentry.planner.engine.selection import Selection
from filamentry.planner.engine.time_limits import time_blockers
from filamentry.planner.engine.types import (
    Blocker,
    LevelResult,
    PlanningProblem,
    PlanResult,
    PlanStatus,
    Printer,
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

    if not with_proposals or result.status is not PlanStatus.INFEASIBLE:
        return result

    return replace(result, proposals=find_proposals(prepared, result, solve, meter))


def solve(prepared: Prepared, meter: Meter) -> PlanResult:
    """One plan, without proposals."""
    selection = screen(prepared, meter.aside(meter.max_steps // 3))
    schedule = _schedule(prepared, selection, meter)
    result = _result(prepared, selection, schedule, meter)
    violations = check_plan(prepared.problem, result, prepared.calendar)

    if violations:
        raise InvalidPlanError(f"the plan breaks {[item.kind.value for item in violations]}")

    return result


def _schedule(prepared: Prepared, selection: Selection, meter: Meter) -> Schedule:
    """The plan for the selected runs. Runs that a fixed moment makes impossible drop out."""
    if not selection.run_ids and not prepared.problem.active:
        return Schedule(None)

    while True:
        printer = _only_printer(prepared, selection.run_ids)

        if printer is None:
            found = certain_blockers(prepared, selection.run_ids, meter)

            if not found:
                schedule = spread_over_printers(prepared, selection.run_ids, meter)
                return _with_honest_reason(prepared, schedule)
        else:
            schedule = OnePrinter(prepared, printer, selection.run_ids, meter).solve()

            if not schedule.impossible:
                return schedule

            if not prepared.horizon_is_enough:
                return _with_honest_reason(prepared, schedule)

            found = time_blockers(prepared, printer, selection.run_ids, meter)

        if not _block(prepared, selection, found):
            # It is about the running print alone: leaving out more runs changes nothing.
            return Schedule(None, impossible=True)


def _with_honest_reason(prepared: Prepared, schedule: Schedule) -> Schedule:
    """Finding nothing before the end of a calendar that is too short proves nothing."""
    if schedule.best is not None or prepared.horizon_is_enough:
        return schedule

    return Schedule(None, why_none=UnplacedReason.BEYOND_HORIZON)


def _block(prepared: Prepared, selection: Selection, found: list[Blocker]) -> bool:
    """Whether this leaves fewer runs to plan."""
    before = len(selection.run_ids)
    named = {blocker.deadline_id for blocker in selection.blockers}

    for blocker in found:
        if blocker.deadline_id is None or blocker.deadline_id not in named:
            selection.block(prepared, blocker)

    return len(selection.run_ids) < before


def _only_printer(prepared: Prepared, run_ids: Iterable[str]) -> Printer | None:
    """The printer to plan when no other one plays a part."""
    in_use = {active.printer_id for active in prepared.problem.active}

    for run_id in run_ids:
        in_use |= {printer.id for printer in prepared.printers_for(prepared.runs[run_id])}

    involved = [printer for printer in prepared.printers if printer.id in in_use]

    return involved[0] if len(involved) == 1 else None


def _result(
    prepared: Prepared, selection: Selection, schedule: Schedule, meter: Meter
) -> PlanResult:
    best = schedule.best
    draft = None if best is None else best.draft
    assembler = Assembler(prepared, draft)
    unplaced = _with_the_rest(selection, schedule)
    ran_out = any(item.reason is UnplacedReason.OUT_OF_TIME for item in unplaced)
    has_soft_deadline = _has_soft_deadline(prepared, selection.run_ids)
    has_clock_times = assembler.has_clock_times

    levels = level_results(prepared, schedule, has_soft_deadline, has_clock_times)
    knows_fastest = has_clock_times and schedule.fastest_finish is not None

    return PlanResult(
        status=_status(selection, unplaced, levels),
        levels=levels,
        planned=assembler.planned,
        removals=assembler.removals(),
        visits=assembler.visits(),
        spools=assembler.spools(),
        totals=assembler.totals(),
        unplaced=unplaced,
        blockers=tuple(selection.blockers),
        reasons=win_reasons(prepared, schedule, has_soft_deadline) if has_clock_times else (),
        retry_risks=retry_risks(prepared, draft, meter),
        proposals=(),
        fastest_finish_at=to_instant(schedule.fastest_finish or 0) if knows_fastest else None,
        fastest_visits=schedule.fastest_visits if knows_fastest else None,
        has_clock_times=has_clock_times,
        budget_exhausted=meter.exhausted or ran_out,
        unknown_spool_ids=prepared.unknown_spool_ids,
        horizon_end_at=to_instant(prepared.calendar.horizon_end),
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

    if any(item.reason in UNDECIDED_REASONS for item in unplaced):
        return PlanStatus.TIMED_OUT

    if unplaced or not all(level.proven for level in levels):
        return PlanStatus.FEASIBLE

    return PlanStatus.OPTIMAL


def _has_soft_deadline(prepared: Prepared, run_ids: set[str]) -> bool:
    concerned = run_ids | set(prepared.active)

    return any(
        not deadline.hard and concerned & set(deadline.run_ids)
        for deadline in prepared.problem.deadlines
    )
