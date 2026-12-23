"""Checks the input and gives the other parts one view on it, sorted by identifier."""

from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import Decimal
from functools import cached_property
from zoneinfo import ZoneInfo

from filamentry.planner.engine.calendar import Calendar, to_seconds
from filamentry.planner.engine.matching import is_accepted
from filamentry.planner.engine.material import Need, to_mg_down, to_mg_up
from filamentry.planner.engine.types import (
    ActiveRun,
    ChannelNeed,
    DayKind,
    GateState,
    InvalidProblemError,
    PlanningProblem,
    Printer,
    Run,
    Spool,
    SpoolPin,
)

_ZERO = Decimal(0)
_DAY_S = 86_400
_LONGEST_HORIZON_DAYS = 400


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
        if run.no_overnight_running is not None:
            return run.no_overnight_running

        return self.problem.rules.no_overnight_running

    def no_swaps_at_night(self, run_id: str) -> bool:
        """Also for the run on the bed now, which follows the project rule."""
        run = self.runs.get(run_id)

        if run is not None and run.no_overnight_swaps is not None:
            return run.no_overnight_swaps

        return self.problem.rules.no_overnight_swaps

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


def build_calendar(problem: PlanningProblem) -> Calendar:
    """Far enough for every print to wait days for its turn, plus the owner's days away."""
    zone = ZoneInfo(problem.hours.timezone)
    first_day = problem.as_of.astimezone(zone).date()

    printing = sum(run.duration_s or 0 for run in problem.runs)
    away = sum(1 for item in problem.hours.exceptions if item.kind is not DayKind.HOME)
    latest = problem.as_of

    for instant in _named_instants(problem):
        latest = max(latest, instant)

    days_ahead = (latest - problem.as_of).days + 2
    day_count = 30 + 3 * (printing // _DAY_S) + away + len(problem.runs) + days_ahead

    return Calendar(
        problem.hours, first_day - timedelta(days=1), min(day_count, _LONGEST_HORIZON_DAYS)
    )


def _named_instants(problem: PlanningProblem) -> Iterable[datetime]:
    yield from (pin.start_at for pin in problem.start_pins)
    yield from (run.finish_at for run in problem.active if run.finish_at is not None)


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
    _check_no_cycle(problem)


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


def order_pairs(problem: PlanningProblem) -> set[tuple[str, str]]:
    """Every pair of an order pin, so the order holds when a run in between is left out."""
    return {
        (earlier, later)
        for pin in problem.order_pins
        for position, earlier in enumerate(pin.run_ids)
        for later in pin.run_ids[position + 1 :]
    }


def _check_no_cycle(problem: PlanningProblem) -> None:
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

    while before:
        free = {run_id for run_id, waits in before.items() if not waits}

        if not free:
            raise InvalidProblemError(f"these runs wait for each other: {sorted(before)}")

        before = {run_id: waits - free for run_id, waits in before.items() if run_id not in free}
