"""Checks the input and gives the other parts one view on it, sorted by identifier."""

from collections.abc import Iterable
from decimal import Decimal
from functools import cached_property

from filamentry.planner.engine.calendar import Calendar, to_seconds
from filamentry.planner.engine.horizon import build_calendar, reaches_far_enough
from filamentry.planner.engine.matching import is_accepted
from filamentry.planner.engine.material import Need, to_mg_down, to_mg_up
from filamentry.planner.engine.run_rules import (
    can_print,
    in_waiting_order,
    may_switch,
    no_running_at_night,
    no_swaps_at_night,
)
from filamentry.planner.engine.types import (
    ActiveRun,
    ChannelNeed,
    GateState,
    InvalidProblemError,
    PlanningProblem,
    Printer,
    Run,
    Spool,
    SpoolPin,
)

_ZERO = Decimal(0)


class Prepared:
    """A checked problem with lookups. ``calendar`` can be shared between variants of a problem."""

    def __init__(self, problem: PlanningProblem, calendar: Calendar | None = None) -> None:
        check(problem)

        self.problem = problem
        self.start = to_seconds(problem.as_of)
        self.runs = {run.id: run for run in sorted(problem.runs, key=lambda run: run.id)}
        self.printers = tuple(sorted(problem.printers, key=lambda printer: printer.id))
        self.pins = {(pin.run_id, pin.channel): pin for pin in problem.spool_pins}
        self.start_pins = {pin.run_id: to_seconds(pin.start_at) for pin in problem.start_pins}
        self.completed = {done.run_id: done for done in problem.completed}
        self.active = {run.run_id: run for run in problem.active}
        self.calendar = calendar or build_calendar(problem)

        # Spools with an unknown amount stay out; the result names them.
        known = [spool for spool in problem.spools if spool.available_g is not None]
        self.spools: tuple[Spool, ...] = tuple(sorted(known, key=lambda spool: spool.id))
        self.spool_index = {spool.id: index for index, spool in enumerate(self.spools)}

    def changed_to(self, problem: PlanningProblem) -> Prepared:
        """A variant of the problem. The calendar is only made again when it is too short."""
        variant = Prepared(problem, self.calendar)

        return variant if variant.horizon_is_enough else Prepared(problem)

    @cached_property
    def horizon_is_enough(self) -> bool:
        """Whether "no plan before the end of the calendar" means that there is none at all."""
        return reaches_far_enough(self.problem, self.calendar)

    @cached_property
    def capacities(self) -> tuple[int, ...]:
        """Milligrams each spool may give. A negative balance gives nothing."""
        return tuple(max(0, to_mg_down(spool.available_g or _ZERO)) for spool in self.spools)

    @cached_property
    def unknown_spool_ids(self) -> tuple[str, ...]:
        return tuple(sorted(s.id for s in self.problem.spools if s.available_g is None))

    @cached_property
    def waits_for(self) -> dict[str, frozenset[str]]:
        """Runs that must be off the bed first: dependencies, and the tests of pending gates."""
        before: dict[str, set[str]] = {run_id: set() for run_id in self.runs}

        for dependency in self.problem.dependencies:
            if dependency.after in before:
                before[dependency.after].add(dependency.before)

        for gate in self.problem.gates:
            if gate.state is not GateState.PENDING:
                continue

            for run_id in gate.dependents:
                if run_id in before:
                    before[run_id].update(gate.tests)

        return {run_id: frozenset(ids) for run_id, ids in before.items()}

    def with_dependents(self, run_ids: Iterable[str]) -> frozenset[str]:
        """These runs and everything that cannot start without them."""
        dropped = set(run_ids)
        grew = True

        while grew:
            more = {
                run_id
                for run_id, before in self.waits_for.items()
                if run_id not in dropped and before & dropped
            }
            dropped |= more
            grew = bool(more)

        return frozenset(dropped)

    def tentative_gates(self, run_id: str) -> tuple[str, ...]:
        """Pending gates before this run, also through the runs it waits for."""
        gates: set[str] = set()
        visited: set[str] = set()
        queue = [run_id]

        while queue:
            current = queue.pop()

            if current in visited:
                continue

            visited.add(current)
            queue.extend(self.waits_for.get(current, ()))
            gates.update(
                gate.id
                for gate in self.problem.gates
                if gate.state is GateState.PENDING and current in gate.dependents
            )

        return tuple(sorted(gates))

    def no_running_at_night(self, run: Run) -> bool:
        return no_running_at_night(self.problem, run)

    def no_swaps_at_night(self, run_id: str) -> bool:
        """Also for the run on the bed now, which follows the project rule."""
        return no_swaps_at_night(self.problem, self.runs.get(run_id))

    def printers_for(self, run: Run) -> list[Printer]:
        return [printer for printer in self.printers if can_print(printer, run)]

    def accepted_spools(self, run: Run, need: ChannelNeed) -> tuple[int, ...]:
        pin: SpoolPin | None = self.pins.get((run.id, need.channel))

        return tuple(
            index for index, spool in enumerate(self.spools) if is_accepted(spool, need, pin)
        )

    def needs(self, run_ids: Iterable[str]) -> list[Need]:
        """Filament of runs whose amounts are known. Channels that use nothing need no spool."""
        needs: list[Need] = []

        for run_id in sorted(run_ids):
            run = self.runs[run_id]
            slots = max((printer.channel_count for printer in self.printers_for(run)), default=1)

            for need in run.channels:
                if need.reserve_g is None or need.grams is None:
                    raise ValueError(f"run {run_id} has unknown grams")

                if need.reserve_g == 0:
                    continue

                needs.append(
                    Need(
                        run_id=run_id,
                        channel=need.channel,
                        reserve_mg=to_mg_up(need.reserve_g),
                        estimate_mg=to_mg_up(need.grams),
                        spools=self.accepted_spools(run, need),
                        may_switch=may_switch(run, need),
                        most_spools=slots,
                    )
                )

        return needs

    def active_on(self, printer_id: str) -> ActiveRun | None:
        return next((run for run in self.problem.active if run.printer_id == printer_id), None)


def check(problem: PlanningProblem) -> None:
    """Refuse input that contradicts itself. Impossible wishes are not errors: those get a plan."""
    _check_unique("run", [run.id for run in problem.runs])
    _check_unique("spool", [spool.id for spool in problem.spools])
    _check_unique("printer", [printer.id for printer in problem.printers])
    _check_unique("spool pin", [f"{pin.run_id}:{pin.channel}" for pin in problem.spool_pins])
    _check_unique("start pin", [pin.run_id for pin in problem.start_pins])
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

    for run in problem.runs:
        if run.duration_s is not None and run.duration_s < 0:
            raise InvalidProblemError(f"run {run.id} has a negative duration")

        for need in run.channels:
            if (need.grams or _ZERO) < 0 or (need.reserve_g or _ZERO) < 0:
                raise InvalidProblemError(f"run {run.id} has negative grams")
