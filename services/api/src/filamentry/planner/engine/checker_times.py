"""The part of the checker that looks at the clock: hours, nights, overlaps, waiting, deadlines."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from filamentry.planner.engine.calendar import Calendar, to_seconds
from filamentry.planner.engine.types import FitGate, PlannedRun, PlanningProblem, Removal
from filamentry.planner.engine.violations import (
    Violation,
    ViolationKind,
    pending_gates,
    waiting_pairs,
)


@dataclass(frozen=True)
class _Times:
    """One planned run in seconds."""

    run_id: str
    printer_id: str
    loading: int
    start: int
    finish: int
    removal: int
    removed: int


class TimeCheck:
    def __init__(
        self,
        problem: PlanningProblem,
        planned: Sequence[PlannedRun],
        removals: Sequence[Removal],
        calendar: Calendar,
    ) -> None:
        self.violations: list[Violation] = []
        self._problem = problem
        self._planned = planned
        self._removals = removals
        self._calendar = calendar
        self._runs = {run.id: run for run in problem.runs}
        self._printers = {printer.id: printer for printer in problem.printers}

    def _report(self, kind: ViolationKind, subject: str) -> None:
        self.violations.append(Violation(kind, subject))

    def check(self) -> None:
        times: list[_Times] = []

        for item in self._planned:
            converted = _in_seconds(item)

            if converted is None:
                self._report(ViolationKind.MISSING_TIME, item.run_id)
            else:
                times.append(converted)
                self._check_lengths(item, converted)
                self._check_hours(converted)

        self._check_takeoffs()
        self._check_printers(times)
        self._check_operator(times)
        self._check_spools_in_one_place(times)
        self._check_waiting(times)
        self._check_deadlines(times)

    def _check_lengths(self, item: PlannedRun, times: _Times) -> None:
        run = self._runs[item.run_id]
        allowances = self._problem.allowances
        loading = len(item.loads) * allowances.loading_s

        if (
            times.finish - times.start != run.duration_s
            or times.start - times.loading != loading
            or times.removed - times.removal != allowances.handling_s
            or times.removal < times.finish + allowances.cooling_s
        ):
            self._report(ViolationKind.WRONG_LENGTH, run.id)

        if times.loading < to_seconds(self._problem.as_of):
            self._report(ViolationKind.STARTS_TOO_EARLY, run.id)

        for pin in self._problem.start_pins:
            if pin.run_id == run.id and to_seconds(pin.start_at) != times.start:
                self._report(ViolationKind.PIN_IGNORED, run.id)

    def _check_hours(self, times: _Times) -> None:
        run = self._runs[times.run_id]
        rules = self._problem.rules
        attended = [(times.loading, times.start), (times.removal, times.removed)]

        self._check_attended(
            run.id, attended, _or_else(run.no_overnight_swaps, rules.no_overnight_swaps)
        )

        if _or_else(run.no_overnight_running, rules.no_overnight_running) and self._is_asleep(
            times.start, times.finish
        ):
            self._report(ViolationKind.OVERNIGHT_RUNNING, run.id)

    def _check_attended(self, run_id: str, blocks: list[tuple[int, int]], quiet: bool) -> None:
        for begin, end in blocks:
            windows = self._calendar.windows

            if not any(window.begin <= begin and end <= window.end for window in windows):
                self._report(ViolationKind.OUTSIDE_OPERATOR_HOURS, run_id)

            if quiet and self._is_asleep(begin, end):
                self._report(ViolationKind.OVERNIGHT_SWAP, run_id)

    def _is_asleep(self, begin: int, end: int) -> bool:
        return any(sleep.begin < end and begin < sleep.end for sleep in self._calendar.sleeps)

    def _check_takeoffs(self) -> None:
        """The print on the bed now comes off once, after it ended and cooled."""
        if not self._planned and not self._removals:
            return  # there is no plan to check

        removals = {removal.run_id: removal for removal in self._removals}

        for active in self._problem.active:
            removal = removals.get(active.run_id)

            if removal is None or active.finish_at is None:
                self._report(ViolationKind.MISSING_TIME, active.run_id)
                continue

            begin, end = to_seconds(removal.start_at), to_seconds(removal.end_at)
            ready = to_seconds(active.finish_at) + self._problem.allowances.cooling_s

            if end - begin != self._problem.allowances.handling_s or begin < ready:
                self._report(ViolationKind.WRONG_LENGTH, active.run_id)

            if begin < to_seconds(self._problem.as_of):
                self._report(ViolationKind.STARTS_TOO_EARLY, active.run_id)

            self._check_attended(
                active.run_id, [(begin, end)], self._problem.rules.no_overnight_swaps
            )

    def _check_printers(self, times: list[_Times]) -> None:
        for printer_id in sorted(self._printers):
            free_at = max(
                (to_seconds(r.end_at) for r in self._removals if r.printer_id == printer_id),
                default=to_seconds(self._problem.as_of),
            )

            for item in sorted((t for t in times if t.printer_id == printer_id), key=_by_start):
                if item.loading < free_at:
                    self._report(ViolationKind.PRINTER_BUSY, item.run_id)

                free_at = item.removed

    def _check_operator(self, times: list[_Times]) -> None:
        """One pair of hands: attended work never overlaps."""
        blocks = [(item.loading, item.start, item.run_id) for item in times]
        blocks += [(item.removal, item.removed, item.run_id) for item in times]
        blocks += [(to_seconds(r.start_at), to_seconds(r.end_at), r.run_id) for r in self._removals]

        self._report_overlaps(blocks, ViolationKind.OPERATOR_BUSY)

    def _check_spools_in_one_place(self, times: list[_Times]) -> None:
        spans = {item.run_id: item for item in times}
        used: dict[str, list[tuple[int, int, str]]] = {}

        for item in self._planned:
            span = spans.get(item.run_id)
            spool_ids = {use.spool_id for channel in item.channels for use in channel.uses}

            if span is None:
                continue

            for spool_id in sorted(spool_ids):
                used.setdefault(spool_id, []).append((span.loading, span.finish, item.run_id))

        for active in self._problem.active:
            begin = to_seconds(self._problem.as_of)
            end = begin if active.finish_at is None else to_seconds(active.finish_at)

            for spool_id in active.spool_ids:
                used.setdefault(spool_id, []).append((begin, end, active.run_id))

        for spool_id in sorted(used):
            self._report_overlaps(used[spool_id], ViolationKind.SPOOL_IN_TWO_PLACES)

    def _report_overlaps(self, blocks: list[tuple[int, int, str]], kind: ViolationKind) -> None:
        for position, (begin, end, _) in enumerate(blocks):
            for other_begin, other_end, run_id in blocks[position + 1 :]:
                if begin < other_end and other_begin < end:
                    self._report(kind, run_id)

    def _check_waiting(self, times: list[_Times]) -> None:
        started = {item.run_id: item.start for item in times}
        removed = {item.run_id: item.removed for item in times}
        removed |= {item.run_id: to_seconds(item.end_at) for item in self._removals}

        for before, after, kind in waiting_pairs(self._problem):
            if before not in removed or after not in started:
                continue

            is_order_pin = kind is ViolationKind.PIN_IGNORED
            free_at = started.get(before, 0) if is_order_pin else removed[before]

            if started[after] < free_at:
                self._report(kind, after)

        for gate in pending_gates(self._problem):
            if gate.review_s:
                self._check_review(gate, started, removed)

    def _check_review(
        self, gate: FitGate, started: dict[str, int], removed: dict[str, int]
    ) -> None:
        """There is a moment for the owner to look at the tests before the dependents start."""
        completed = {item.run_id: item.ended_at for item in self._problem.completed}
        ends = [removed[test] for test in gate.tests if test in removed]
        ends += [to_seconds(end) for test in gate.tests if (end := completed.get(test)) is not None]
        ready = max([to_seconds(self._problem.as_of), *ends])

        for run_id in gate.dependents:
            if run_id not in started:
                continue

            has_time = any(
                max(window.begin, ready) + gate.review_s <= min(window.end, started[run_id])
                for window in self._calendar.windows
            )

            if not has_time:
                self._report(ViolationKind.FIT_GATE, run_id)

    def _check_deadlines(self, times: list[_Times]) -> None:
        removed = {item.run_id: item.removed for item in times}
        removed |= {item.run_id: to_seconds(item.end_at) for item in self._removals}

        for deadline in self._problem.deadlines:
            ends = [removed[run_id] for run_id in deadline.run_ids if run_id in removed]

            if deadline.hard and ends and max(ends) > to_seconds(deadline.at):
                self._report(ViolationKind.HARD_DEADLINE, deadline.id)


def _or_else(own: bool | None, project: bool) -> bool:
    return project if own is None else own


def _by_start(times: _Times) -> tuple[int, str]:
    return (times.start, times.run_id)


def _in_seconds(item: PlannedRun) -> _Times | None:
    moments = (
        item.loading_start_at,
        item.start_at,
        item.finish_at,
        item.removal_start_at,
        item.removal_end_at,
    )
    known: list[datetime] = [moment for moment in moments if moment is not None]

    if len(known) != len(moments):
        return None

    return _Times(item.run_id, item.printer_id, *(to_seconds(moment) for moment in known))
