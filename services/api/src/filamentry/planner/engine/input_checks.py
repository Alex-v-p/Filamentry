"""Refuses input that contradicts itself."""

from collections.abc import Iterable
from decimal import Decimal

from filamentry.planner.engine.run_rules import in_waiting_order
from filamentry.planner.engine.types import (
    InvalidProblemError,
    PlanningProblem,
    Printer,
    Spool,
)

_ZERO = Decimal(0)


def check(problem: PlanningProblem) -> None:
    """Refuse input that contradicts itself. Impossible wishes are not errors: those get a plan."""
    _check_unique("run", [run.id for run in problem.runs])
    _check_unique("spool", [spool.id for spool in problem.spools])
    _check_unique("printer", [printer.id for printer in problem.printers])
    _check_unique("spool pin", [f"{pin.run_id}:{pin.channel}" for pin in problem.spool_pins])
    _check_unique("start pin", [pin.run_id for pin in problem.start_pins])
    _check_unique("place pin", [pin.run_id for pin in problem.place_pins])
    _check_unique("active printer", [run.printer_id for run in problem.active])

    for run in problem.runs:
        _check_unique(f"channel of run {run.id}", [str(need.channel) for need in run.channels])

    planned = {run.id for run in problem.runs}
    frozen = {done.run_id for done in problem.completed} | {run.run_id for run in problem.active}

    if planned & frozen:
        raise InvalidProblemError(f"runs are both planned and done: {sorted(planned & frozen)}")

    _check_known("run", _named_runs(problem), planned | frozen)
    _check_known("spool", {pin.spool_id for pin in problem.spool_pins}, _ids(problem.spools))
    _check_known("printer", {run.printer_id for run in problem.active}, _ids(problem.printers))
    _check_amounts(problem)
    _check_sleep_hours(problem)
    _check_no_circle(problem)


def _check_no_circle(problem: PlanningProblem) -> None:
    _, in_a_circle = in_waiting_order(problem)

    if in_a_circle:
        raise InvalidProblemError(f"these runs wait for each other: {in_a_circle}")


def _check_sleep_hours(problem: PlanningProblem) -> None:
    """Without sleep hours a rule about the night would silently mean nothing."""
    if problem.hours.sleep is not None:
        return

    rules = problem.rules
    about_the_night = (
        rules.no_overnight_running
        or rules.no_overnight_swaps
        or rules.prefer_daytime_finish
        or any(run.no_overnight_running or run.no_overnight_swaps for run in problem.runs)
    )

    if about_the_night:
        raise InvalidProblemError("a rule about the night needs sleep hours")


def _ids(items: Iterable[Spool | Printer]) -> set[str]:
    return {item.id for item in items}


def _named_runs(problem: PlanningProblem) -> set[str]:
    named = {pin.run_id for pin in problem.spool_pins} | {pin.run_id for pin in problem.start_pins}
    named |= {pin.run_id for pin in problem.place_pins} | set(problem.first_run_ids)

    for dependency in problem.dependencies:
        named |= {dependency.before, dependency.after}

    for gate in problem.gates:
        named |= {*gate.tests, *gate.dependents}

    for pin in problem.order_pins:
        named |= set(pin.run_ids)

    for deadline in problem.deadlines:
        named |= set(deadline.run_ids)

    return named


def _check_unique(what: str, ids: list[str]) -> None:
    if len(set(ids)) != len(ids):
        raise InvalidProblemError(f"the same {what} is given twice")


def _check_known(what: str, named: set[str], known: set[str]) -> None:
    if not named <= known:
        raise InvalidProblemError(f"unknown {what}: {sorted(named - known)}")


def _check_amounts(problem: PlanningProblem) -> None:
    allowances = problem.allowances
    seconds = [allowances.handling_s, allowances.cooling_s, allowances.loading_s]
    seconds += [problem.rules.finish_tolerance_s, *(gate.review_s for gate in problem.gates)]

    if min(seconds) < 0:
        raise InvalidProblemError("allowances and the tolerance cannot be negative")

    if allowances.swap_before_every_start and any(gate.review_s for gate in problem.gates):
        raise InvalidProblemError("a review that is part of the swap takes no time of its own")

    if any(pin.place < 1 for pin in problem.place_pins):
        raise InvalidProblemError("places are counted from 1")

    for spool in problem.spools:
        if (spool.new_g or _ZERO) < 0 or any(line.grams < 0 for line in spool.held):
            raise InvalidProblemError(f"spool {spool.id} has negative grams to give")

    for run in problem.runs:
        if run.duration_s is not None and run.duration_s < 0:
            raise InvalidProblemError(f"run {run.id} has a negative duration")

        for need in run.channels:
            if (need.grams or _ZERO) < 0 or (need.reserve_g or _ZERO) < 0:
                raise InvalidProblemError(f"run {run.id} has negative grams")
