"""Plans over several printers, and the fixed moments that not even the best case can meet.

The search over several printers proves nothing. A bound per run does: the earliest moment it can
be off the bed when no other run is in its way, except those it waits for.
"""

from collections.abc import Collection
from dataclasses import replace

from filamentry.planner.engine.assemble import Assembler
from filamentry.planner.engine.build_timing import released_at
from filamentry.planner.engine.calendar import to_instant, to_seconds
from filamentry.planner.engine.checker import check_schedule
from filamentry.planner.engine.drafts import Draft
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.one_printer import Schedule
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.run_rules import in_waiting_order
from filamentry.planner.engine.several_printers import SeveralPrinters
from filamentry.planner.engine.time_screening import unavoidable_loads
from filamentry.planner.engine.types import Blocker, BlockerKind, Deadline, GateState, Run


def spread_over_printers(prepared: Prepared, run_ids: Collection[str], meter: Meter) -> Schedule:
    def is_valid(draft: Draft) -> bool:
        assembler = Assembler(prepared, draft)

        return not check_schedule(
            prepared.problem,
            assembler.planned,
            assembler.removals(),
            has_clock_times=assembler.has_clock_times,
            calendar=prepared.calendar,
        )

    return SeveralPrinters(prepared, run_ids, meter, is_valid).solve()


def certain_blockers(prepared: Prepared, run_ids: Collection[str], meter: Meter) -> list[Blocker]:
    """Start times first: a deadline can be met again once the pinned run is out of the way."""
    earliest = _Earliest(prepared, run_ids)

    if earliest.missed_pins:
        return [Blocker(BlockerKind.START_PIN, (run_id,)) for run_id in earliest.missed_pins]

    missed = [
        deadline
        for deadline in sorted(prepared.problem.deadlines, key=lambda item: item.id)
        if deadline.hard and earliest.misses(deadline)
    ]

    return [_deadline_blocker(prepared, run_ids, missed, deadline, meter) for deadline in missed]


def _deadline_blocker(
    prepared: Prepared,
    run_ids: Collection[str],
    missed: list[Deadline],
    deadline: Deadline,
    meter: Meter,
) -> Blocker:
    """With the moment at which these runs can be done, as far as the simple rules can tell."""
    others = [item for item in prepared.problem.deadlines if item.hard and item not in missed]
    softened = replace(prepared.problem, deadlines=(*others, replace(deadline, hard=False)))
    variant = Prepared(softened, prepared.calendar)
    best = spread_over_printers(variant, run_ids, meter.aside(meter.max_steps // 3)).best
    earliest = None if best is None else to_instant(to_seconds(deadline.at) + best.score.late)

    return Blocker(
        BlockerKind.HARD_DEADLINE,
        tuple(sorted(set(run_ids) & set(deadline.run_ids))),
        deadline_id=deadline.id,
        earliest_at=earliest,
    )


class _Earliest:
    """Per run the earliest moment it can be off the bed. No plan can be faster."""

    def __init__(self, prepared: Prepared, run_ids: Collection[str]) -> None:
        self._prepared = prepared
        self._run_ids = run_ids
        self._free_at = {printer.id: prepared.start for printer in prepared.printers}
        self._off_bed: dict[str, int] = {}
        self._finished: dict[str, int] = {}
        self.missed_pins: list[str] = []

        for active in prepared.problem.active:
            known = prepared.start if active.finish_at is None else to_seconds(active.finish_at)
            removed = self._removed(active.run_id, max(known, prepared.start))
            self._free_at[active.printer_id] = removed
            self._off_bed[active.run_id] = removed
            self._finished[active.run_id] = known

        in_order, _ = in_waiting_order(prepared.problem)

        for run_id in in_order:
            if run_id in run_ids and run_id not in prepared.undated:
                self._add(prepared.runs[run_id])

    def misses(self, deadline: Deadline) -> bool:
        moments = self._finished if deadline.at_finish else self._off_bed
        ends = [moments[run_id] for run_id in deadline.run_ids if run_id in moments]

        return max(ends, default=0) > to_seconds(deadline.at)

    def _add(self, run: Run) -> None:
        prepared = self._prepared
        lead = unavoidable_loads(prepared, run, self._run_ids) * (
            prepared.problem.allowances.loading_s
        )
        ready = min(self._free_at[printer.id] for printer in prepared.printers_for(run))
        start = prepared.calendar.first_start(
            prepared.calendar.attended_hours(no_overnight_swaps=prepared.no_swaps_at_night(run.id)),
            ready=ready,
            lead=lead,
            duration=run.duration_s or 0,
            not_before=self._released_at(run.id),
            awake=prepared.no_running_at_night(run),
        )

        # No moment before the end of the calendar: the search says what that means.
        start = ready if start is None else start
        pinned = prepared.start_pins.get(run.id)

        if pinned is not None:
            if pinned < start:
                self.missed_pins.append(run.id)

            start = max(start, pinned)

        self._finished[run.id] = start + (run.duration_s or 0)
        self._off_bed[run.id] = self._removed(run.id, self._finished[run.id])

    def _released_at(self, run_id: str) -> int:
        prepared = self._prepared
        off_bed = self._off_bed
        before = [off_bed[other] for other in prepared.waits_for[run_id] if other in off_bed]
        released = max([released_at(prepared, run_id), *before])

        for gate in prepared.problem.gates:
            waits = gate.state is GateState.PENDING and run_id in gate.dependents
            tests = [off_bed[test] for test in gate.tests if test in off_bed]

            if waits and gate.review_s and tests:
                review = prepared.calendar.attended.fit(max(tests), gate.review_s)
                released = max(released, review.end if review else 0)

        return released

    def _removed(self, run_id: str, finish: int) -> int:
        hours = self._prepared.calendar.attended_hours(
            no_overnight_swaps=self._prepared.no_swaps_at_night(run_id)
        )
        allowances = self._prepared.problem.allowances
        block = hours.fit(finish + allowances.cooling_s, allowances.handling_s)

        return finish if block is None else block.end
