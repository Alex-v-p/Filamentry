"""Checks the input and gives the other parts one view on it, sorted by identifier."""

from collections.abc import Iterable
from decimal import Decimal
from functools import cached_property

from filamentry.planner.engine.calendar import Calendar, to_seconds
from filamentry.planner.engine.horizon import build_calendar, reaches_far_enough
from filamentry.planner.engine.input_checks import check
from filamentry.planner.engine.matching import is_accepted
from filamentry.planner.engine.material import Fit, Need, Stock, check_fit, to_mg_down, to_mg_up
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.run_rules import (
    can_print,
    may_switch,
    no_running_at_night,
    no_swaps_at_night,
    order_pairs,
    undated_runs,
)
from filamentry.planner.engine.types import (
    ActiveRun,
    ChannelNeed,
    GateState,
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
        self._fits: dict[frozenset[str], Fit] = {}
        self._needs: dict[str, tuple[Need, ...]] = {}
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
    def capacities(self) -> Stock:
        """Milligrams each spool may give. A negative balance gives nothing."""
        left = tuple(max(0, to_mg_down(spool.available_g or _ZERO)) for spool in self.spools)
        for_new = tuple(
            amount if spool.new_g is None else min(amount, to_mg_down(spool.new_g))
            for spool, amount in zip(self.spools, left, strict=True)
        )

        return Stock(left, for_new)

    @cached_property
    def held(self) -> dict[tuple[str, int], tuple[tuple[int, int], ...]]:
        """Per run and channel: the spools it already had, with the milligrams."""
        lines: dict[tuple[str, int], list[tuple[int, int]]] = {}

        for index, spool in enumerate(self.spools):
            for line in spool.held:
                here = (index, to_mg_down(line.grams))
                lines.setdefault((line.run_id, line.channel), []).append(here)

        return {key: tuple(items) for key, items in lines.items()}

    @cached_property
    def undated(self) -> frozenset[str]:
        """Runs that are planned without times, with everything that comes after them."""
        undated = undated_runs(self.problem)
        pairs = order_pairs(self.problem)
        grew = bool(undated)

        while grew:
            more = {later for earlier, later in pairs if earlier in undated and later in self.runs}
            following = undated | self.with_dependents(undated) | more
            grew = following != undated
            undated = following

        return frozenset(undated)

    @cached_property
    def by_rank(self) -> dict[str, int]:
        """The place of every run in the order that decides between equals."""
        ordered = sorted(self.runs.values(), key=lambda run: (run.rank, run.id))

        return {run.id: place for place, run in enumerate(ordered)}

    @cached_property
    def has_ranks(self) -> bool:
        """Without ranks the order of equal plans means nothing to the owner."""
        return len({run.rank for run in self.runs.values()}) > 1

    @cached_property
    def needed(self) -> frozenset[str]:
        """Needed runs, and the optional ones that a needed run waits for."""
        needed = {run.id for run in self.runs.values() if not run.optional}
        queue = list(needed)

        while queue:
            for before in self.waits_for[queue.pop()]:
                if before in self.runs and before not in needed:
                    needed.add(before)
                    queue.append(before)

        return frozenset(needed)

    def places(self, run_ids: Iterable[str]) -> dict[str, int]:
        """The pinned places when exactly these runs are planned.

        ASSUMPTION(undated-place): runs without times come last, whatever place they are pinned
        to: plates that don't wait for the new slice go first.
        """
        dated = set(run_ids) - self.undated
        last_free = len(dated)
        places: dict[str, int] = {}

        # Several places past the end keep their order.
        for pin in sorted(self.problem.place_pins, key=lambda pin: (-pin.place, pin.run_id)):
            if pin.run_id not in dated:
                continue

            places[pin.run_id] = min(pin.place, last_free)

            if pin.place > last_free:
                last_free -= 1

        return places

    def accepted_places(self, run_ids: Iterable[str]) -> dict[str, int]:
        """The places in the accepted plan when exactly these runs are planned with times.

        Counted over the accepted runs among them: the others move up around one that is gone.
        """
        planned = set(run_ids)
        still_there = sorted(
            (item for item in self.problem.accepted if item.run_id in planned),
            key=lambda item: (item.place, item.run_id),
        )

        return {item.run_id: place for place, item in enumerate(still_there, start=1)}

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

    def with_all_before(self, run_id: str) -> frozenset[str]:
        """This run and everything that has to be printed before it, step by step."""
        found: set[str] = set()
        queue = [run_id]

        while queue:
            current = queue.pop()

            if current not in found:
                found.add(current)
                queue.extend(self.waits_for.get(current, ()))

        return frozenset(found)

    def tentative_gates(self, run_id: str) -> tuple[str, ...]:
        """Pending gates before this run, also through the runs it waits for."""
        before = self.with_all_before(run_id)

        return tuple(
            sorted(
                gate.id
                for gate in self.problem.gates
                if gate.state is GateState.PENDING and before & set(gate.dependents)
            )
        )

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
        return [need for run_id in sorted(run_ids) for need in self._needs_of(run_id)]

    def fit(self, run_ids: Iterable[str], meter: Meter) -> Fit:
        """Only reuse proofs for this exact stock, pins and set of runs."""
        key = frozenset(run_ids)
        if key in self._fits:
            return self._fits[key]

        answer = check_fit(self.needs(key), self.capacities, meter)
        if answer is not Fit.UNDECIDED and len(self._fits) < 4096:
            self._fits[key] = answer

        return answer

    def _needs_of(self, run_id: str) -> tuple[Need, ...]:
        if run_id in self._needs:
            return self._needs[run_id]

        needs: list[Need] = []
        run = self.runs[run_id]
        slots = max((printer.channel_count for printer in self.printers_for(run)), default=1)

        for need in run.channels:
            if need.reserve_g is None or need.grams is None:
                if run.waits_for_slice:
                    continue  # nothing is held until the new slice says how much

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
                    held=self.held.get((run_id, need.channel), ()),
                )
            )

        self._needs[run_id] = tuple(needs)
        return self._needs[run_id]

    def active_on(self, printer_id: str) -> ActiveRun | None:
        return next((run for run in self.problem.active if run.printer_id == printer_id), None)
