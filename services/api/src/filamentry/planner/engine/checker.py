"""Checks a plan against every hard constraint, without looking at how it was made.

It shares only the input side with the solver: the calendar of the owner's hours and the rule for
which spool a channel accepts. Everything else is worked out again from the plan itself.
"""

from collections.abc import Sequence
from decimal import Decimal

from filamentry.planner.engine.calendar import Calendar
from filamentry.planner.engine.checker_times import TimeCheck
from filamentry.planner.engine.checker_turns import (
    TurnCheck,
    place_violations,
    runs_without_times,
)
from filamentry.planner.engine.horizon import build_calendar
from filamentry.planner.engine.matching import is_accepted
from filamentry.planner.engine.types import (
    ChannelNeed,
    GateState,
    PlannedChannel,
    PlannedRun,
    PlanningProblem,
    PlanResult,
    Printer,
    Removal,
    Run,
    SlotLoad,
    SpoolUse,
)
from filamentry.planner.engine.violations import Violation, ViolationKind, waiting_pairs

__all__ = ["Violation", "ViolationKind", "check_plan", "check_schedule"]


def check_plan(
    problem: PlanningProblem, result: PlanResult, calendar: Calendar | None = None
) -> tuple[Violation, ...]:
    """All hard constraints, and that every run is either planned or named as left out."""
    violations = check_schedule(
        problem,
        result.planned,
        result.removals,
        has_clock_times=result.has_clock_times,
        calendar=calendar,
    )

    named = [run.run_id for run in result.planned] + [item.run_id for item in result.unplaced]
    missing = [
        Violation(ViolationKind.RUN_NOT_ACCOUNTED_FOR, run.id)
        for run in problem.runs
        if named.count(run.id) != 1
    ]

    return (*violations, *missing)


def check_schedule(
    problem: PlanningProblem,
    planned: Sequence[PlannedRun],
    removals: Sequence[Removal],
    *,
    has_clock_times: bool,
    calendar: Calendar | None = None,
) -> tuple[Violation, ...]:
    check = _Check(problem, planned)
    check.runs_and_filament()
    check.slots()
    check.order()

    without_times = runs_without_times(problem)
    dated = [item for item in check.known if item.run_id not in without_times]
    dated.sort(key=_by_start)
    found = [*check.violations, *place_violations(problem, dated)]
    found += [
        Violation(ViolationKind.TIME_WITHOUT_A_DATE, item.run_id)
        for item in check.known
        if item.run_id in without_times and (item.start_at or item.finish_at or item.loads)
    ]

    if not has_clock_times:
        return tuple(found)

    calendar = calendar or build_calendar(problem)
    times = TimeCheck(problem, dated, removals, calendar)
    times.check()
    turns = TurnCheck(problem, dated, removals, calendar)

    return (*found, *times.violations, *turns.violations())


class _Check:
    def __init__(self, problem: PlanningProblem, planned: Sequence[PlannedRun]) -> None:
        self.violations: list[Violation] = []
        self._problem = problem
        self._runs = {run.id: run for run in problem.runs}
        self._printers = {printer.id: printer for printer in problem.printers}
        self.known = [item for item in planned if item.run_id in self._runs]

        for item in planned:
            if item.run_id not in self._runs:
                self._report(ViolationKind.UNKNOWN_RUN, item.run_id)

    def _report(self, kind: ViolationKind, subject: str) -> None:
        self.violations.append(Violation(kind, subject))

    # --- What is printed, where and from which spool ---------------------------------------------

    def runs_and_filament(self) -> None:
        seen: set[str] = set()
        booked: dict[str, Decimal] = {}
        new: dict[str, Decimal] = {}

        for item in self.known:
            run = self._runs[item.run_id]

            if item.run_id in seen:
                self._report(ViolationKind.RUN_TWICE, item.run_id)

            seen.add(item.run_id)
            self._check_ready(run)
            self._check_printer(run, item.printer_id)
            self._check_channels(run, item)

            for channel in item.channels:
                for use in channel.uses:
                    booked[use.spool_id] = booked.get(use.spool_id, Decimal(0)) + use.reserved_g

                    if not self._had_it_already(run.id, channel.channel, use):
                        new[use.spool_id] = new.get(use.spool_id, Decimal(0)) + use.reserved_g

        available = {spool.id: spool.available_g for spool in self._problem.spools}

        for spool_id, grams in sorted(booked.items()):
            on_spool = available.get(spool_id)

            if on_spool is None or grams > on_spool:
                self._report(ViolationKind.SPOOL_OVERBOOKED, spool_id)

        for spool in self._problem.spools:
            if spool.new_g is not None and new.get(spool.id, Decimal(0)) > spool.new_g:
                self._report(ViolationKind.TOO_MUCH_ON_A_SPOOL_IN_USE, spool.id)

    def _had_it_already(self, run_id: str, channel: int, use: SpoolUse) -> bool:
        """The same line on the same spool, for no more grams than the accepted plan holds."""
        return any(
            (line.run_id, line.channel) == (run_id, channel) and use.reserved_g <= line.grams
            for spool in self._problem.spools
            if spool.id == use.spool_id
            for line in spool.held
        )

    def _check_ready(self, run: Run) -> None:
        failed = any(
            gate.state is GateState.FAILED and run.id in gate.dependents
            for gate in self._problem.gates
        )
        unknown = run.duration_s is None or any(need.grams is None for need in run.channels)
        outdated = run.holds_older_version and not run.older_version_allowed

        # The repeat of a plate may wait in the plan for the slice that will tell.
        unknown = (unknown or not run.channels) and not run.waits_for_slice

        if failed or unknown or outdated:
            self._report(ViolationKind.RUN_NOT_READY, run.id)

    def _check_printer(self, run: Run, printer_id: str) -> None:
        printer = self._printers.get(printer_id)
        used = [need for need in run.channels if need.grams != 0]

        if (
            printer is None
            or (run.printer_ids is not None and printer_id not in run.printer_ids)
            or not run.requires.issubset(printer.capabilities)
            or len(used) > printer.channel_count
        ):
            self._report(ViolationKind.PRINTER_CANNOT_PRINT, run.id)

    def _check_channels(self, run: Run, item: PlannedRun) -> None:
        planned = {channel.channel: channel for channel in item.channels}
        known = {need.channel for need in run.channels}

        if len(planned) != len(item.channels) or not planned.keys() <= known:
            self._report(ViolationKind.WRONG_GRAMS, run.id)

        for need in run.channels:
            channel = planned.get(need.channel, PlannedChannel(need.channel, ()))
            reserved = sum((use.reserved_g for use in channel.uses), Decimal(0))

            expected = Decimal(0) if need.reserve_g is None else need.reserve_g

            if reserved != expected or any(use.reserved_g <= 0 for use in channel.uses):
                self._report(ViolationKind.WRONG_GRAMS, run.id)

            self._check_spools(run, need, channel)

    def _check_spools(self, run: Run, need: ChannelNeed, channel: PlannedChannel) -> None:
        spools = {spool.id: spool for spool in self._problem.spools}
        pins = self._problem.spool_pins
        pin = next((p for p in pins if (p.run_id, p.channel) == (run.id, need.channel)), None)
        allowed = need.allow_spool_switch

        if allowed is None:
            allowed = run.allow_spool_switch

        if len(channel.uses) > 1 and not allowed:
            self._report(ViolationKind.SPOOL_SWITCH, run.id)

        for use in channel.uses:
            spool = spools.get(use.spool_id)

            if pin is not None and pin.spool_id != use.spool_id:
                self._report(ViolationKind.PIN_IGNORED, run.id)
            elif spool is None or not is_accepted(spool, need, pin):
                self._report(ViolationKind.WRONG_SPOOL, run.id)

    # --- What is in the slots --------------------------------------------------------------------

    def slots(self) -> None:
        """Follow every load in order of time: each use finds its spool in the slot it names."""
        content = {
            printer.id: {item.slot: item.spool_id for item in printer.loaded}
            for printer in self._problem.printers
        }

        without_times = runs_without_times(self._problem)

        for item in sorted(self.known, key=_order_of_loading):
            printer = self._printers.get(item.printer_id)

            if printer is None or item.run_id in without_times:
                continue

            for load in item.loads:
                self._put(content, printer, load, item.run_id)

            uses = {use.spool_id: use.slot for channel in item.channels for use in channel.uses}

            for spool_id, slot in sorted(uses.items()):
                holds_it = slot is not None and content[printer.id].get(slot) == spool_id

                if slot is None or not holds_it or slot > printer.channel_count:
                    self._report(ViolationKind.WRONG_SLOT, item.run_id)

    def _put(
        self, content: dict[str, dict[int, str]], printer: Printer, load: SlotLoad, run_id: str
    ) -> None:
        is_a_slot = 1 <= load.slot <= printer.channel_count

        if not is_a_slot or content[printer.id].get(load.slot) != load.replaces:
            self._report(ViolationKind.WRONG_SLOT, run_id)

        for held in content.values():
            for slot in [slot for slot, spool_id in held.items() if spool_id == load.spool_id]:
                del held[slot]

        content[printer.id][load.slot] = load.spool_id

    # --- Order, also without clock times ---------------------------------------------------------

    def order(self) -> None:
        place = {item.run_id: (item.printer_id, item.position) for item in self.known}
        done = {item.run_id for item in self._problem.completed}
        done |= {item.run_id for item in self._problem.active}

        for before, after, kind in waiting_pairs(self._problem):
            if after not in place or before in done:
                continue

            if before not in place:
                # An order pin says nothing about a run that is left out.
                if kind is not ViolationKind.PIN_IGNORED:
                    self._report(kind, after)

                continue

            same_printer = place[before][0] == place[after][0]

            if same_printer and place[before][1] >= place[after][1]:
                self._report(kind, after)


def _by_start(item: PlannedRun) -> float:
    """Without clock times the plan's own order stays as it is."""
    return 0.0 if item.start_at is None else item.start_at.timestamp()


def _order_of_loading(item: PlannedRun) -> float:
    """Without clock times the plan's own order stays as it is."""
    return 0.0 if item.loading_start_at is None else item.loading_start_at.timestamp()
