"""Plans for more than one printer: a few simple rules, and the best outcome of them.

One owner serves all printers and a spool is in one place at a time, so the printers cannot be
planned apart. This part is a heuristic: it never claims that its plan is the best one, and not
finding a plan is no proof that there is none.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from filamentry.planner.engine.build_timing import release_after_reviews
from filamentry.planner.engine.calendar import AttendedHours, Block, to_seconds
from filamentry.planner.engine.drafts import (
    Candidate,
    Draft,
    Placement,
    SlotBoard,
    Takeoff,
    pick,
    score_draft,
    spool_key,
)
from filamentry.planner.engine.material import Allocation, AllocationSearch, Portion
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.one_printer import OnePrinter, Schedule
from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.run_rules import can_print, order_pairs
from filamentry.planner.engine.types import GateState, Printer, UnplacedReason

_MOST_ALLOCATIONS = 12

type _Portions = tuple[tuple[int, tuple[Portion, ...]], ...]
type _Rule = Callable[["_Option"], tuple[int, ...]]


@dataclass(frozen=True)
class _Option:
    """One run on one printer, as early as it can go now."""

    run_id: str
    printer: Printer
    loading_start: int
    start: int
    finish: int
    removal: Block
    work_behind: int  # printing in the longest chain that waits for this run, itself included


@dataclass
class _Floor:
    """Everything that is settled so far."""

    boards: dict[str, SlotBoard]
    free_at: dict[str, int]
    attended: list[tuple[int, int]] = field(default_factory=list)
    spool_use: list[tuple[int, str, int, int]] = field(default_factory=list)
    removed_at: dict[str, int] = field(default_factory=dict)
    started_at: dict[str, int] = field(default_factory=dict)
    placements: list[Placement] = field(default_factory=list)
    takeoffs: list[Takeoff] = field(default_factory=list)
    clock: int = 0  # work is added in order of time, so that slots stay true


_RULES: tuple[_Rule, ...] = (
    lambda option: (option.start, -option.work_behind),
    lambda option: (option.finish, -option.work_behind),
    lambda option: (option.start, option.start - option.finish),
    lambda option: (-option.work_behind, option.finish),
)


class SeveralPrinters:
    def __init__(
        self,
        prepared: Prepared,
        run_ids: Iterable[str],
        meter: Meter,
        is_valid: Callable[[Draft], bool],
    ) -> None:
        self._prepared = prepared
        self._run_ids = sorted(run_ids)
        self._meter = meter
        self._is_valid = is_valid
        self._needs = prepared.needs(self._run_ids)
        self._earlier = order_pairs(prepared.problem)
        self._work_behind = self._chains()

    def solve(self) -> Schedule:
        candidates = [*self._on_a_single_printer(), *self._spread()]

        if not candidates:
            ran_out = self._meter.exhausted
            why = UnplacedReason.OUT_OF_TIME if ran_out else UnplacedReason.NOT_FOUND
            return Schedule(None, why_none=why)

        tolerance = self._prepared.problem.rules.finish_tolerance_s
        best = pick(candidates, tolerance)
        good = [c.score for c in candidates if c.score.quality == best.score.quality]
        fastest = min(score.finish for score in good)

        return Schedule(
            best,
            fastest_finish=fastest,
            fastest_visits=min(score.visits for score in good if score.finish == fastest),
        )

    # --- Two ways to get plans -------------------------------------------------------------------

    def _on_a_single_printer(self) -> list[Candidate]:
        if self._prepared.problem.active:
            return []

        found: list[Candidate] = []

        for printer in self._prepared.printers:
            if not all(can_print(printer, self._prepared.runs[r]) for r in self._run_ids):
                continue

            meter = self._meter.part(self._meter.remaining // (2 * len(self._prepared.printers)))
            schedule = OnePrinter(self._prepared, printer, self._run_ids, meter).solve()

            if schedule.best is not None and self._is_valid(schedule.best.draft):
                found.append(schedule.best)

        return found

    def _spread(self) -> list[Candidate]:
        search = AllocationSearch(
            self._needs, self._prepared.capacities, self._meter.part(self._meter.remaining // 4)
        )
        found: list[Candidate] = []

        for allocation in search.solutions(_MOST_ALLOCATIONS):
            for rule in _RULES:
                draft = self._build(allocation, rule)

                if draft is not None and self._is_valid(draft):
                    score = score_draft(self._prepared, draft, self._needs, allocation)
                    found.append(Candidate(draft, score, spool_key(self._needs, allocation)))

        return found

    # --- Building one plan -----------------------------------------------------------------------

    def _build(self, allocation: Allocation, rule: _Rule) -> Draft | None:
        floor = self._empty_floor()

        if floor is None:
            return None

        portions: dict[str, _Portions] = {
            run_id: tuple(
                (channel, items)
                for (owner, channel), items in allocation.items()
                if owner == run_id
            )
            for run_id in self._run_ids
        }
        waiting = set(self._run_ids)

        while waiting:
            options = [
                option
                for run_id in sorted(waiting)
                if self._may_go(run_id, waiting)
                for printer in self._prepared.printers_for(self._prepared.runs[run_id])
                if (option := self._option(floor, run_id, printer, portions[run_id])) is not None
            ]
            options = self._respect_pins(options, waiting)
            self._meter.spend(1 + len(options))

            if not options or self._meter.exhausted:
                return None

            chosen = min(options, key=lambda o: (*rule(o), o.run_id, o.printer.id))
            self._settle(floor, chosen, portions[chosen.run_id])
            waiting.remove(chosen.run_id)

        placements = sorted(floor.placements, key=lambda p: (p.start, p.printer_id, p.run_id))

        return Draft(tuple(placements), tuple(floor.takeoffs))

    def _empty_floor(self) -> _Floor | None:
        prepared = self._prepared
        floor = _Floor(
            boards={printer.id: SlotBoard(printer) for printer in prepared.printers},
            free_at={printer.id: prepared.start for printer in prepared.printers},
            clock=prepared.start,
        )

        for active in sorted(prepared.problem.active, key=lambda run: run.printer_id):
            known = prepared.start if active.finish_at is None else to_seconds(active.finish_at)
            finish = max(known, prepared.start)
            block = self._removal(floor, active.run_id, finish)

            if block is None:
                return None

            floor.takeoffs.append(Takeoff(active.run_id, active.printer_id, block))
            floor.attended.append((block.begin, block.end))
            floor.free_at[active.printer_id] = block.end
            floor.removed_at[active.run_id] = block.end

            for spool_id in active.spool_ids:
                if spool_id in prepared.spool_index:
                    index = prepared.spool_index[spool_id]
                    floor.spool_use.append((index, active.printer_id, prepared.start, finish))

        return floor

    def _may_go(self, run_id: str, waiting: set[str]) -> bool:
        if self._prepared.waits_for[run_id] & waiting:
            return False

        return not any(later == run_id and earlier in waiting for earlier, later in self._earlier)

    def _option(
        self, floor: _Floor, run_id: str, printer: Printer, portions: _Portions
    ) -> _Option | None:
        prepared = self._prepared
        run = prepared.runs[run_id]
        duration = run.duration_s or 0
        spools = sorted({portion.spool for _, items in portions for portion in items})

        if len(spools) > printer.channel_count:
            return None

        missing = floor.boards[printer.id].missing(prepared.spools[index].id for index in spools)
        lead = len(missing) * prepared.problem.allowances.loading_s
        hours = prepared.calendar.attended_hours(
            no_overnight_swaps=prepared.no_swaps_at_night(run_id)
        )
        ready = max(floor.free_at[printer.id], floor.clock)
        not_before = max(ready + lead, self._released_at(floor, run_id))
        pin = prepared.start_pins.get(run_id)

        for segment in hours.segments[hours.index_at(ready) :]:
            start = max(segment.begin + lead, not_before, pin or 0)

            while start <= segment.end:
                later = self._pushed_to(floor, run_id, printer.id, spools, start, lead, duration)

                if later is None:
                    removal = self._removal(floor, run_id, start + duration, (start - lead, start))

                    if removal is None or (pin is not None and start != pin):
                        return None

                    return _Option(
                        run_id=run_id,
                        printer=printer,
                        loading_start=start - lead,
                        start=start,
                        finish=start + duration,
                        removal=removal,
                        work_behind=self._work_behind[run_id],
                    )

                start = later

        return None

    def _pushed_to(
        self,
        floor: _Floor,
        run_id: str,
        printer_id: str,
        spools: list[int],
        start: int,
        lead: int,
        duration: int,
    ) -> int | None:
        """A later start to try when this one clashes with something; None when it is fine."""
        begin = start - lead
        finish = start + duration

        for busy_begin, busy_end in floor.attended:
            if busy_begin < start and begin < busy_end:
                return busy_end + lead

        for index, other_printer, used_from, used_until in floor.spool_use:
            clashes = begin < used_until and used_from < finish

            if index in spools and other_printer != printer_id and clashes:
                return used_until + lead

        if self._prepared.no_running_at_night(self._prepared.runs[run_id]):
            sleep = self._prepared.calendar.sleep_during(start, finish)

            if sleep is not None:
                return sleep.end

        if self._prepared.problem.rules.prefer_daytime_finish:
            sleep = self._prepared.calendar.sleep_at(finish)

            if sleep is not None:
                return sleep.end - duration

        return None

    def _released_at(self, floor: _Floor, run_id: str) -> int:
        """When its tests are reviewed and everything it waits for is off the bed."""
        prepared = self._prepared
        before = prepared.waits_for[run_id]
        released = [release_after_reviews(prepared, run_id)]
        released += [floor.removed_at[other] for other in before if other in floor.removed_at]
        released += [
            floor.started_at[earlier]
            for earlier, later in self._earlier
            if later == run_id and earlier in floor.started_at
        ]

        for gate in prepared.problem.gates:
            if gate.state is not GateState.PENDING or run_id not in gate.dependents:
                continue

            ends = [floor.removed_at[test] for test in gate.tests if test in floor.removed_at]

            if ends and gate.review_s:
                block = prepared.calendar.attended.fit(max(ends), gate.review_s)
                released.append(block.end if block else prepared.calendar.horizon_end + 1)

        return max(released)

    def _removal(
        self, floor: _Floor, run_id: str, finish: int, also_busy: tuple[int, int] = (0, 0)
    ) -> Block | None:
        hours: AttendedHours = self._prepared.calendar.attended_hours(
            no_overnight_swaps=self._prepared.no_swaps_at_night(run_id)
        )
        allowances = self._prepared.problem.allowances
        busy = sorted([*floor.attended, also_busy])
        ready = finish + allowances.cooling_s

        while True:
            block = hours.fit(ready, allowances.handling_s)

            if block is None:
                return None

            clash = next(
                (end for begin, end in busy if begin < block.end and block.begin < end), None
            )

            if clash is None:
                return block

            ready = clash

    def _respect_pins(self, options: list[_Option], waiting: set[str]) -> list[_Option]:
        """Do not run past a start time the owner fixed for a run that is still to come."""
        pins = {run_id: at for run_id, at in self._prepared.start_pins.items() if run_id in waiting}

        def is_in_the_way(option: _Option) -> bool:
            for run_id, pinned_at in pins.items():
                if run_id == option.run_id:
                    continue

                printers = self._prepared.printers_for(self._prepared.runs[run_id])
                only_here = [printer.id for printer in printers] == [option.printer.id]

                if option.start > pinned_at or (only_here and option.removal.end > pinned_at):
                    return True

            return False

        return [option for option in options if not is_in_the_way(option)]

    def _settle(self, floor: _Floor, option: _Option, portions: _Portions) -> None:
        prepared = self._prepared
        printer_id = option.printer.id
        board = floor.boards[printer_id]
        spools = sorted({portion.spool for _, items in portions for portion in items})
        spool_ids = [prepared.spools[index].id for index in spools]

        for other_id, other in floor.boards.items():
            if other_id != printer_id:
                for spool_id in spool_ids:
                    other.take_out(spool_id)

        loads = board.load(spool_ids, frozenset(), {})

        floor.placements.append(
            Placement(
                run_id=option.run_id,
                printer_id=printer_id,
                portions=portions,
                slots=tuple((index, board.slot_of(prepared.spools[index].id)) for index in spools),
                loads=loads,
                loading_start=option.loading_start,
                start=option.start,
                finish=option.finish,
                removal=option.removal,
            )
        )
        floor.attended += [
            (option.loading_start, option.start),
            (option.removal.begin, option.removal.end),
        ]
        floor.spool_use += [
            (index, printer_id, option.loading_start, option.finish) for index in spools
        ]
        floor.free_at[printer_id] = option.removal.end
        floor.removed_at[option.run_id] = option.removal.end
        floor.started_at[option.run_id] = option.start
        floor.clock = option.loading_start

    def _chains(self) -> dict[str, int]:
        chains: dict[str, int] = {}

        def chain(run_id: str) -> int:
            if run_id not in chains:
                after = [r for r in self._run_ids if run_id in self._prepared.waits_for[r]]
                behind = max((chain(other) for other in after), default=0)
                chains[run_id] = (self._prepared.runs[run_id].duration_s or 0) + behind

            return chains[run_id]

        for run_id in self._run_ids:
            chain(run_id)

        return chains
