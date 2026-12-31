"""The part of the checker about whose turn it is: places, the first project, a missing slice."""

from collections.abc import Iterator, Sequence

from filamentry.planner.engine.calendar import Calendar, Span, to_seconds
from filamentry.planner.engine.types import PlannedRun, PlanningProblem, Removal, Run
from filamentry.planner.engine.violations import (
    Violation,
    ViolationKind,
    pending_gates,
    waiting_pairs,
)


def runs_without_times(problem: PlanningProblem) -> frozenset[str]:
    """Runs whose slice has no date or no figures, and everything that comes after them."""
    without = {
        run.id
        for run in problem.runs
        if run.waits_for_slice
        and (
            run.not_before is None
            or run.duration_s is None
            or not run.channels
            or any(None in (need.grams, need.reserve_g) for need in run.channels)
        )
    }

    for _ in problem.runs:
        without |= {after for before, after, _ in waiting_pairs(problem) if before in without}

    return frozenset(without & {run.id for run in problem.runs})


def place_violations(
    problem: PlanningProblem, planned: Sequence[PlannedRun]
) -> tuple[Violation, ...]:
    """``planned`` are the runs with times, in the order in which they start."""
    actual = {item.run_id: place for place, item in enumerate(planned, start=1)}
    wrong: list[Violation] = []
    last_place = len(planned)

    for pin in sorted(problem.place_pins, key=lambda item: (-item.place, item.run_id)):
        if pin.run_id not in actual:
            continue

        expected = min(pin.place, last_place)
        last_place -= int(pin.place > last_place)

        if actual[pin.run_id] != expected:
            wrong.append(Violation(ViolationKind.PIN_IGNORED, pin.run_id))

    return tuple(wrong)


class TurnCheck:
    """``planned`` are the runs with times, in the order in which they start."""

    def __init__(
        self,
        problem: PlanningProblem,
        planned: Sequence[PlannedRun],
        removals: Sequence[Removal],
        calendar: Calendar,
    ) -> None:
        self._problem = problem
        self._planned = planned
        self._calendar = calendar
        self._now = to_seconds(problem.as_of)
        self._runs = {run.id: run for run in problem.runs}
        self._pinned = {pin.run_id for pin in problem.place_pins}
        self._started: dict[str, int] = {}
        self._finished: dict[str, int] = {}
        self._removed = {item.run_id: to_seconds(item.end_at) for item in removals}

        for item in planned:
            if item.start_at and item.finish_at and item.removal_end_at:
                self._started[item.run_id] = to_seconds(item.start_at)
                self._finished[item.run_id] = to_seconds(item.finish_at)
                self._removed[item.run_id] = to_seconds(item.removal_end_at)

        for active in problem.active:
            if active.finish_at is not None:
                self._finished[active.run_id] = max(self._now, to_seconds(active.finish_at))

    def violations(self) -> tuple[Violation, ...]:
        first_ones = set(self._problem.first_run_ids)
        found: list[Violation] = []

        for place, item in enumerate(self._planned, start=1):
            run = self._runs[item.run_id]
            is_next = place == 1
            must_come_after = [
                other for other in self._waiting_at(item) if not (is_next and other.waits_for_slice)
            ]

            if is_next and run.waits_for_slice and self._could_go(item, must_come_after):
                found.append(Violation(ViolationKind.SLICE_IS_MISSING, run.id))

            if run.id in first_ones or run.id in self._pinned:
                continue

            if self._could_go(item, [o for o in must_come_after if o.id in first_ones]):
                found.append(Violation(ViolationKind.PROJECT_NOT_FIRST, run.id))

        return tuple(found)

    def _waiting_at(self, item: PlannedRun) -> list[Run]:
        """Runs that start later and that could have had this place."""
        now = self._started.get(item.run_id, self._now)

        def is_held_back(run: Run) -> bool:
            return any(
                after == run.id and self._started.get(before, 0) >= now
                for before, after, kind in waiting_pairs(self._problem)
                if kind is ViolationKind.PIN_IGNORED
            )

        return [
            self._runs[other.run_id]
            for other in self._planned
            if self._started.get(other.run_id, 0) > now
            and other.printer_id == item.printer_id
            and other.run_id not in self._pinned
            and not is_held_back(self._runs[other.run_id])
        ]

    def _could_go(self, item: PlannedRun, others: list[Run]) -> bool:
        """Whether one of the others could have started no later than this run did."""
        started = self._started.get(item.run_id, self._now)
        before = [
            other.run_id
            for other in self._planned
            if other.printer_id == item.printer_id and self._started.get(other.run_id, 0) < started
        ]
        before = before or [
            active.run_id for active in self._problem.active if active.printer_id == item.printer_id
        ]
        on_bed = before[-1] if before else None

        return any(self._earliest_start(run, item.printer_id, on_bed) <= started for run in others)

    # --- The first moment a run could have started -----------------------------------------------

    def _earliest_start(self, run: Run, printer_id: str, on_bed: str | None) -> int:
        allowances = self._problem.allowances
        printer = next(item for item in self._problem.printers if item.id == printer_id)
        off_bed = dict(self._removed)
        ready = self._now
        lead = 0
        is_quiet = self._is_quiet(run.id)

        if allowances.swap_before_every_start:
            lead = allowances.handling_s

            if on_bed is not None:
                ready = self._finished[on_bed] + allowances.cooling_s
                off_bed[on_bed] = ready
                is_quiet = is_quiet or self._is_quiet(on_bed)
        elif on_bed is not None:
            cooled = self._finished[on_bed] + allowances.cooling_s
            ready = self._end_of_work(cooled, allowances.handling_s, self._is_quiet(on_bed))
            off_bed[on_bed] = ready
        elif printer.swap_before_first:
            lead = allowances.handling_s

        released = self._released(run, off_bed)
        start = self._first_start(run, ready, lead, released, is_quiet)
        pins = [to_seconds(p.start_at) for p in self._problem.start_pins if p.run_id == run.id]

        return max([start, *pins])

    def _released(self, run: Run, off_bed: dict[str, int]) -> int:
        moments = [self._now]

        if run.not_before is not None:
            handling = self._problem.allowances.handling_s
            moments.append(
                self._end_of_work(to_seconds(run.not_before), handling, self._is_quiet(run.id))
            )

        for before, after, kind in waiting_pairs(self._problem):
            if after == run.id and kind is not ViolationKind.PIN_IGNORED:
                moments.append(off_bed.get(before, 0))

        ended = {
            item.run_id: to_seconds(item.ended_at)
            for item in self._problem.completed
            if item.ended_at is not None
        }

        for gate in pending_gates(self._problem):
            if run.id in gate.dependents and gate.review_s:
                tests = [off_bed.get(test, ended.get(test, 0)) for test in gate.tests]
                moments.append(self._end_of_work(max([self._now, *tests]), gate.review_s, False))

        return max(moments)

    def _first_start(self, run: Run, ready: int, lead: int, released: int, is_quiet: bool) -> int:
        duration = run.duration_s or 0
        rules = self._problem.rules
        own = run.no_overnight_running
        only_awake = rules.no_overnight_running if own is None else own

        for stretch in self._stretches(is_quiet):
            start = max(max(stretch.begin, ready) + lead, released)

            while start <= stretch.end:
                sleep = self._sleep_in(start, start + duration) if only_awake else None

                if sleep is None:
                    return start

                start = sleep.end

        return self._calendar.horizon_end + 1

    def _end_of_work(self, ready: int, length: int, is_quiet: bool) -> int:
        for stretch in self._stretches(is_quiet):
            end = max(stretch.begin, ready) + length

            if end <= stretch.end:
                return end

        return self._calendar.horizon_end + 1

    def _stretches(self, is_quiet: bool) -> Iterator[Span]:
        """The operator windows, without the sleep hours when nobody may act in them."""
        for window in self._calendar.windows:
            begin = window.begin

            for sleep in self._calendar.sleeps if is_quiet else ():
                if sleep.end <= begin or window.end <= sleep.begin:
                    continue

                if begin < sleep.begin:
                    yield Span(begin, sleep.begin)

                begin = sleep.end

            if begin < window.end:
                yield Span(begin, window.end)

    def _is_quiet(self, run_id: str) -> bool:
        run = self._runs.get(run_id)
        own = None if run is None else run.no_overnight_swaps

        return self._problem.rules.no_overnight_swaps if own is None else own

    def _sleep_in(self, begin: int, end: int) -> Span | None:
        return next((s for s in self._calendar.sleeps if s.begin < end and begin < s.end), None)
