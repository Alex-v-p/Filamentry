"""What holds for a single run: where it can print, what the night means for it, what goes first."""

from filamentry.planner.engine.types import (
    ChannelNeed,
    GateState,
    PlanningProblem,
    Printer,
    Run,
)


def may_switch(run: Run, need: ChannelNeed) -> bool:
    if need.allow_spool_switch is not None:
        return need.allow_spool_switch

    return run.allow_spool_switch


def can_print(printer: Printer, run: Run) -> bool:
    if run.printer_ids is not None and printer.id not in run.printer_ids:
        return False

    if not run.requires <= printer.capabilities:
        return False

    return used_channels(run) <= printer.channel_count


def used_channels(run: Run) -> int:
    return sum(1 for need in run.channels if need.reserve_g != 0)


def no_running_at_night(problem: PlanningProblem, run: Run) -> bool:
    if run.no_overnight_running is not None:
        return run.no_overnight_running

    return problem.rules.no_overnight_running


def no_swaps_at_night(problem: PlanningProblem, run: Run | None) -> bool:
    """None is the run on the bed now, which follows the project rule."""
    if run is not None and run.no_overnight_swaps is not None:
        return run.no_overnight_swaps

    return problem.rules.no_overnight_swaps


def undated_runs(problem: PlanningProblem) -> set[str]:
    """Runs that wait for a slice without a date, or without the figures to work out their times."""
    return {
        run.id
        for run in problem.runs
        if run.waits_for_slice
        and (
            run.not_before is None
            or run.duration_s is None
            or not run.channels
            or any(need.grams is None or need.reserve_g is None for need in run.channels)
        )
    }


def swaps_before_first(problem: PlanningProblem, printer: Printer) -> bool:
    """Whether the first start on a printer that stands still comes at the end of a swap."""
    return printer.swap_before_first or problem.allowances.swap_before_every_start


def order_pairs(problem: PlanningProblem) -> set[tuple[str, str]]:
    """Every pair of an order pin, so the order holds when a run in between is left out."""
    return {
        (earlier, later)
        for pin in problem.order_pins
        for position, earlier in enumerate(pin.run_ids)
        for later in pin.run_ids[position + 1 :]
    }


def in_waiting_order(problem: PlanningProblem) -> tuple[list[str], list[str]]:
    """The runs, each one after everything it waits for, and those that wait for each other."""
    before: dict[str, set[str]] = {run.id: set() for run in problem.runs}

    pairs = {(item.before, item.after) for item in problem.dependencies} | order_pairs(problem)
    pairs |= {
        (test, dependent)
        for gate in problem.gates
        if gate.state is GateState.PENDING
        for test in gate.tests
        for dependent in gate.dependents
    }

    for earlier, later in pairs:
        if later in before and earlier in before:
            before[later].add(earlier)

    ordered: list[str] = []

    while before:
        free = {run_id for run_id, waits in before.items() if not waits}

        if not free:
            break

        ordered += sorted(free)
        before = {run_id: waits - free for run_id, waits in before.items() if run_id not in free}

    return ordered, sorted(before)
