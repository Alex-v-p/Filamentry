"""Plain enumeration for tiny problems: the answer the solver is compared with in tests.

It tries every order, every division over spools, every useful moment in the next operator
windows and every choice of what stays in the slots. Nothing is clever here on purpose. One
printer, no spool switches, and only runs that are ready to plan and have a time.
"""

from bisect import bisect_left, bisect_right
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from itertools import combinations, permutations, product

from filamentry.planner.engine.calendar import Calendar, to_seconds
from filamentry.planner.engine.horizon import build_calendar
from filamentry.planner.engine.oracle_spools import Loading, Order, SpoolPlans
from filamentry.planner.engine.types import (
    GateState,
    PlanningProblem,
    Run,
)

type _Block = tuple[int, int, int]  # begin, end, window


@dataclass(frozen=True)
class OracleAnswer:
    seconds_late: int
    night_finishes: int
    fastest_finish: int
    fastest_visits: int
    visits: int
    finish: int
    # A wish that is switched off is 0 here.
    spool_loads: int
    leftovers: int
    moved_places: int
    moved_spools: int
    order: tuple[int, ...]  # the ranks in order of starting


@dataclass(frozen=True)
class _Leaf:
    late: int
    nights: int
    finish: int
    visits: int
    loading: Loading

    @property
    def quality(self) -> tuple[int, int]:
        return (self.late, self.nights)


@dataclass(frozen=True)
class _Partial:
    """The first runs of an order with their times."""

    ended: tuple[tuple[str, int, int], ...]  # run, end of the print, off the bed
    on_bed: str | None
    finish: int
    nights: int
    windows: frozenset[int]

    @property
    def removed(self) -> dict[str, int]:
        return {run_id: off_bed for run_id, _, off_bed in self.ended}


def enumerate_best(problem: PlanningProblem, *, windows_ahead: int = 4) -> OracleAnswer | None:
    """None when nothing works. Waits at most ``windows_ahead`` operator windows per step, or until
    a window with a pinned start."""
    return _Oracle(problem, windows_ahead).best()


class _Oracle:
    def __init__(self, problem: PlanningProblem, windows_ahead: int) -> None:
        if len(problem.printers) != 1:
            raise ValueError("the oracle knows one printer")

        if any(run.allow_spool_switch for run in problem.runs):
            raise ValueError("the oracle does not switch spools")

        self._problem = problem
        self._printer = problem.printers[0]
        self._calendar: Calendar = build_calendar(problem)
        self._wakes = [sleep.end for sleep in self._calendar.sleeps]
        self._ahead = windows_ahead
        self._is_one_swap = problem.allowances.swap_before_every_start
        self._start = to_seconds(problem.as_of)
        self._pins = {pin.run_id: to_seconds(pin.start_at) for pin in problem.start_pins}
        self._pinned_windows = {
            index
            for index, window in enumerate(self._calendar.windows)
            if any(window.begin <= pin <= window.end for pin in self._pins.values())
        }
        self._spools = SpoolPlans(problem)
        self._pairs = self._waiting_pairs()
        self._places = self._pinned_places()
        # (seconds late, night finishes, finish): anything beyond this cannot win any more.
        self._bound: tuple[int, int, int] | None = None

    def best(self) -> OracleAnswer | None:
        plans = [
            (order, loading)
            for order in self._orders()
            for loading in self._spools.loadings_for(order)
        ]

        for order, loading in plans:
            for leaf in self._timelines(order, loading):
                found = (*leaf.quality, leaf.finish)
                self._bound = found if self._bound is None else min(self._bound, found)

        if self._bound is None:
            return None

        late, nights, fastest = self._bound
        self._bound = (late, nights, fastest + self._problem.rules.finish_tolerance_s)
        leaves = [
            leaf
            for order, loading in plans
            for leaf in self._timelines(order, loading)
            if leaf.quality == (late, nights)
        ]
        winner = min(leaves, key=lambda leaf: (leaf.visits, leaf.finish, leaf.loading.rank))

        return OracleAnswer(
            seconds_late=late,
            night_finishes=nights,
            fastest_finish=fastest,
            fastest_visits=min(leaf.visits for leaf in leaves if leaf.finish == fastest),
            visits=winner.visits,
            finish=winner.finish,
            spool_loads=winner.loading.loads,
            leftovers=winner.loading.leftovers,
            moved_places=winner.loading.moved_places,
            moved_spools=winner.loading.moved_spools,
            order=winner.loading.order,
        )

    # --- Orders and spools -----------------------------------------------------------------------

    def _waiting_pairs(self) -> set[tuple[str, str]]:
        pairs = {(item.before, item.after) for item in self._problem.dependencies}

        for gate in self._problem.gates:
            if gate.state is GateState.PENDING:
                pairs |= set(product(gate.tests, gate.dependents))

        for pin in self._problem.order_pins:
            pairs |= set(combinations(pin.run_ids, 2))

        return pairs

    def _pinned_places(self) -> dict[str, int]:
        places: dict[str, int] = {}
        last = len(self._problem.runs)

        for pin in sorted(self._problem.place_pins, key=lambda pin: (-pin.place, pin.run_id)):
            if pin.place <= last:
                places[pin.run_id] = pin.place
            else:
                places[pin.run_id] = last
                last -= 1

        return places

    def _orders(self) -> Iterator[Order]:
        for order in permutations(self._problem.runs):
            place = {run.id: position for position, run in enumerate(order, start=1)}

            if any(place[a] > place[b] for a, b in self._pairs if a in place and b in place):
                continue

            if all(place[run_id] == wanted for run_id, wanted in self._places.items()):
                yield order

    # --- Times -----------------------------------------------------------------------------------

    def _timelines(self, order: Order, loading: Loading) -> Iterator[_Leaf]:
        active = self._problem.active[0] if self._problem.active else None
        finish = self._start

        if active is not None and active.finish_at is not None:
            finish = max(finish, to_seconds(active.finish_at))

        first = _Partial((), active.run_id if active else None, finish, 0, frozenset())

        yield from self._continue(order, loading, 0, first)

    def _continue(
        self, order: Order, loading: Loading, index: int, partial: _Partial
    ) -> Iterator[_Leaf]:
        if self._is_beaten(partial):
            return

        if index == len(order):
            for block in self._removals(partial, 1):
                done = self._after_removal(partial, block)

                if not self._is_beaten(done):
                    late = self._late(done) or 0
                    yield _Leaf(late, done.nights, done.finish, len(done.windows), loading)

            return

        run = order[index]
        swap = self._swap_before(index)
        lead = swap + loading.per_run[index] * self._problem.allowances.loading_s
        # Whose turn it is depends on what could have gone at once, before any waiting.
        others_from = self._others_could_start(run, order[index + 1 :], index, partial)

        cooled = partial.finish + self._problem.allowances.cooling_s
        # The print on the bed comes off at the beginning of the swap, whenever that will be.
        comes_off_later = partial.on_bed is not None and self._is_one_swap

        if partial.on_bed is None:
            free = [(partial, partial.finish)]
        elif comes_off_later:
            free = [(partial, cooled)]
        else:
            free = [
                (self._after_removal(partial, block), block[1])
                for block in self._removals(partial, self._ahead, self._pinned_windows)
            ]

        for ready_partial, ready in free:
            for start, window in self._starts(run, ready_partial, ready, lead):
                if start >= others_from:
                    continue

                end = start + (run.duration_s or 0)
                night = self._problem.rules.prefer_daytime_finish and self._asleep(end, end)
                before = ready_partial

                if comes_off_later:
                    off_bed = start - lead + swap
                    before = self._after_removal(partial, (start - lead, off_bed, window))

                following = _Partial(
                    ended=before.ended,
                    on_bed=run.id,
                    finish=end,
                    nights=before.nights + int(night),
                    windows=before.windows | {window},
                )

                yield from self._continue(order, loading, index + 1, following)

    def _is_beaten(self, partial: _Partial) -> bool:
        late = self._late(partial)

        if late is None:
            return True

        return self._bound is not None and (late, partial.nights, partial.finish) > self._bound

    def _late(self, partial: _Partial) -> int | None:
        """Seconds late with the runs removed so far, None when a hard deadline is missed."""
        late = 0

        for deadline in self._problem.deadlines:
            ends = [
                finish if deadline.at_finish else off_bed
                for run_id, finish, off_bed in partial.ended
                if run_id in deadline.run_ids
            ]
            over = max(ends, default=0) - to_seconds(deadline.at)

            if over > 0 and deadline.hard:
                return None

            late += max(0, over)

        return late

    def _after_removal(self, partial: _Partial, block: _Block) -> _Partial:
        _, end, window = block

        return _Partial(
            ended=(*partial.ended, (partial.on_bed or "", partial.finish, end)),
            on_bed=None,
            finish=partial.finish,
            nights=partial.nights,
            windows=partial.windows | {window},
        )

    def _removals(
        self, partial: _Partial, windows: int, also: Collection[int] = ()
    ) -> list[_Block]:
        ready = partial.finish + self._problem.allowances.cooling_s
        length = self._problem.allowances.handling_s
        quiet = self._no_swaps(partial.on_bed)
        found: list[_Block] = []

        for index, window in enumerate(self._calendar.windows):
            if window.end < ready or (len(found) >= windows and index not in also):
                continue

            for begin in self._moments(window.begin, window.end, ready, []):
                end = begin + length

                if end <= window.end and not (quiet and self._asleep(begin, end)):
                    found.append((begin, end, index))
                    break

        return found

    def _starts(
        self, run: Run, partial: _Partial, ready: int, lead: int
    ) -> Iterator[tuple[int, int]]:
        duration = run.duration_s or 0
        reviewed = max(self._reviewed_at(run, partial), self._slice_is_in(run))
        pin = self._pins.get(run.id)
        # The print still on the bed comes off in the same swap, so its rule counts too.
        is_quiet = self._no_swaps(run.id) or (
            partial.on_bed is not None and self._no_swaps(partial.on_bed)
        )
        tried = 0

        for index, window in enumerate(self._calendar.windows):
            if window.end < ready or (tried >= self._ahead and index not in self._pinned_windows):
                continue

            by_day = _between(self._wakes, window.begin + duration, window.end + duration)
            extra = [reviewed, *(wake - duration for wake in by_day)]
            extra += [] if pin is None else [pin]
            works = False

            for start in self._moments(window.begin + lead, window.end, ready + lead, extra):
                if start < reviewed or (pin is not None and start != pin):
                    continue

                if is_quiet and self._asleep(start - lead, start):
                    continue

                if self._no_running(run) and self._asleep(start, start + duration):
                    continue

                works = True
                yield start, index

            tried += int(works)

    def _moments(self, begin: int, end: int, ready: int, extra: list[int]) -> list[int]:
        """The only moments in a window that can matter: as early as possible, or just when a rule
        stops being in the way."""
        earliest = max(begin, ready)
        moments = {earliest, *extra, *_between(self._wakes, earliest, end)}

        return sorted(moment for moment in moments if earliest <= moment <= end)

    def _reviewed_at(self, run: Run, partial: _Partial) -> int:
        removed = partial.removed
        completed = {item.run_id: item.ended_at for item in self._problem.completed}
        reviewed = self._start

        for gate in self._problem.gates:
            if gate.state is not GateState.PENDING or run.id not in gate.dependents:
                continue

            ends = [self._start, *(removed[test] for test in gate.tests if test in removed)]
            ends += [to_seconds(end) for test in gate.tests if (end := completed.get(test))]
            reviewed = max(reviewed, max(ends), self._review_end(max(ends), gate.review_s))

        return reviewed

    def _review_end(self, ready: int, length: int) -> int:
        if length == 0:
            return ready

        ends = [
            max(window.begin, ready) + length
            for window in self._calendar.windows
            if max(window.begin, ready) + length <= window.end
        ]

        return min(ends, default=self._calendar.horizon_end + 1)

    def _slice_is_in(self, run: Run) -> int:
        """The end of the first whole swap after the moment the run waits for."""
        if run.not_before is None:
            return self._start

        ready = to_seconds(run.not_before)
        length = self._problem.allowances.handling_s
        ends = [
            begin + length
            for window in self._calendar.windows
            for begin in self._moments(window.begin, window.end, ready, [])
            if begin + length <= window.end
            and not (self._no_swaps(run.id) and self._asleep(begin, begin + length))
        ]

        return min(ends, default=self._calendar.horizon_end + 1)

    # --- Whose turn it is ------------------------------------------------------------------------

    def _swap_before(self, index: int) -> int:
        """Seconds of swapping that belong to the start of the run at this place."""
        is_idle = index == 0 and not self._problem.active
        is_needed = self._is_one_swap or (is_idle and self._printer.swap_before_first)

        return self._problem.allowances.handling_s if is_needed else 0

    def _others_could_start(
        self, run: Run, later: Order, index: int, partial: _Partial
    ) -> int | float:
        """From when a run that comes later in this order would have had to go in its place."""
        first_ones = self._problem.first_run_ids
        waiting_ids = {run.id, *(other.id for other in later)}
        goes_ahead: list[Run] = []

        for other in later:
            is_free = other.id not in self._places and not any(
                before in waiting_ids for before, after in self._pairs if after == other.id
            )
            lacks_slice = index == 0 and other.waits_for_slice
            is_first = other.id in first_ones and run.id not in first_ones
            wins = is_first and run.id not in self._places
            wins |= index == 0 and run.waits_for_slice

            if is_free and wins and not lacks_slice:
                goes_ahead.append(other)

        if partial.on_bed is not None and self._is_one_swap:
            ready = partial.finish + self._problem.allowances.cooling_s
        elif partial.on_bed is not None:
            first_removal = self._removals(partial, 1)

            if not first_removal:
                return float("inf")

            partial = self._after_removal(partial, first_removal[0])
            ready = partial.ended[-1][2]
        else:
            ready = partial.finish

        lead = self._swap_before(index)
        starts = [next(self._starts(other, partial, ready, lead), None) for other in goes_ahead]

        return min((start[0] for start in starts if start), default=float("inf"))

    # --- Nights ----------------------------------------------------------------------------------

    def _asleep(self, begin: int, end: int) -> bool:
        following = bisect_right(self._wakes, begin)
        sleeps = self._calendar.sleeps

        return following < len(sleeps) and sleeps[following].begin < end

    def _no_swaps(self, run_id: str | None) -> bool:
        own = next((run.no_overnight_swaps for run in self._problem.runs if run.id == run_id), None)

        return self._problem.rules.no_overnight_swaps if own is None else own

    def _no_running(self, run: Run) -> bool:
        own = run.no_overnight_running

        return self._problem.rules.no_overnight_running if own is None else own


def _between(moments: list[int], first: int, last: int) -> list[int]:
    return moments[bisect_left(moments, first) : bisect_right(moments, last)]
