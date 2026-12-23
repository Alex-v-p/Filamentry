"""Plain enumeration for tiny problems: the answer the solver is compared with in tests.

It tries every order, every division over spools, every useful moment in the next operator
windows and every choice of what stays in the slots. Nothing is clever here on purpose. One
printer, no spool switches, and only runs that are ready to plan.
"""

from collections.abc import Collection, Iterator
from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations, permutations, product

from filamentry.planner.engine.calendar import Calendar, to_seconds
from filamentry.planner.engine.horizon import build_calendar
from filamentry.planner.engine.matching import is_accepted
from filamentry.planner.engine.types import GateState, PlanningProblem, Run

type _Order = tuple[Run, ...]
type _Block = tuple[int, int, int]  # begin, end, window


@dataclass(frozen=True)
class OracleAnswer:
    seconds_late: int
    night_finishes: int
    fastest_finish: int
    fastest_visits: int
    visits: int
    finish: int
    spool_loads: int
    unusable_g: Decimal


@dataclass(frozen=True)
class _Loading:
    """How many spools go in before each run of an order, and what is wasted in the end."""

    per_run: tuple[int, ...]
    unusable_g: Decimal

    @property
    def rank(self) -> tuple[int, Decimal]:
        return (sum(self.per_run), self.unusable_g)


@dataclass(frozen=True)
class _Leaf:
    late: int
    nights: int
    finish: int
    visits: int
    loading: _Loading

    @property
    def quality(self) -> tuple[int, int]:
        return (self.late, self.nights)


@dataclass(frozen=True)
class _Partial:
    """The first runs of an order with their times."""

    removed: tuple[tuple[str, int], ...]
    on_bed: str | None
    finish: int
    nights: int
    windows: frozenset[int]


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
        self._ahead = windows_ahead
        self._start = to_seconds(problem.as_of)
        self._pins = {pin.run_id: to_seconds(pin.start_at) for pin in problem.start_pins}
        self._pinned_windows = {
            index
            for index, window in enumerate(self._calendar.windows)
            if any(window.begin <= pin <= window.end for pin in self._pins.values())
        }
        # (seconds late, night finishes, finish): anything beyond this cannot win any more.
        self._bound: tuple[int, int, int] | None = None

    def best(self) -> OracleAnswer | None:
        plans = [
            (order, loading) for order in self._orders() for loading in self._loadings_for(order)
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
            spool_loads=winner.loading.rank[0],
            unusable_g=winner.loading.unusable_g,
        )

    # --- Orders and spools -----------------------------------------------------------------------

    def _orders(self) -> Iterator[_Order]:
        pairs = {(item.before, item.after) for item in self._problem.dependencies}

        for gate in self._problem.gates:
            if gate.state is GateState.PENDING:
                pairs |= set(product(gate.tests, gate.dependents))

        for pin in self._problem.order_pins:
            pairs |= set(combinations(pin.run_ids, 2))

        for order in permutations(self._problem.runs):
            place = {run.id: position for position, run in enumerate(order)}

            if all(place[a] < place[b] for a, b in pairs if a in place and b in place):
                yield order

    def _loadings_for(self, order: _Order) -> list[_Loading]:
        loadings = {
            _Loading(per_run, waste)
            for spools, waste in self._allocations(order)
            for per_run in self._load_counts(order, spools, self._loaded(), ())
        }

        if self._problem.allowances.loading_s == 0:
            # Loads take no time: only the total counts, so the best one is enough.
            return sorted(loadings, key=lambda item: (item.rank, item.per_run))[:1]

        return sorted(loadings, key=lambda item: (item.rank, item.per_run))

    def _allocations(self, order: _Order) -> Iterator[tuple[dict[str, frozenset[str]], Decimal]]:
        pins = {(pin.run_id, pin.channel): pin for pin in self._problem.spool_pins}
        needs = [(run, need) for run in order for need in run.channels if need.reserve_g]
        choices = [
            [
                spool
                for spool in self._problem.spools
                if is_accepted(spool, need, pins.get((run.id, need.channel)))
            ]
            for run, need in needs
        ]

        for chosen in product(*choices):
            reserved = {spool.id: spool.available_g or Decimal(0) for spool in self._problem.spools}
            expected = dict(reserved)
            spools: dict[str, set[str]] = {run.id: set() for run in order}

            for (run, need), spool in zip(needs, chosen, strict=True):
                reserved[spool.id] -= need.reserve_g or Decimal(0)
                expected[spool.id] -= need.grams or Decimal(0)
                spools[run.id].add(spool.id)

            if min(reserved.values()) < 0:
                continue

            limit = self._problem.rules.unusable_below_g
            waste = sum((left for left in expected.values() if 0 < left < limit), Decimal(0))
            yield {run_id: frozenset(used) for run_id, used in spools.items()}, waste

    def _loaded(self) -> frozenset[str]:
        return frozenset(item.spool_id for item in self._printer.loaded)

    def _load_counts(
        self,
        order: _Order,
        spools: dict[str, frozenset[str]],
        loaded: frozenset[str],
        counts: tuple[int, ...],
    ) -> Iterator[tuple[int, ...]]:
        if len(counts) == len(order):
            yield counts
            return

        needed = spools[order[len(counts)].id]
        others = sorted(loaded - needed)
        room = min(self._printer.channel_count - len(needed), len(others))

        for kept in combinations(others, room):
            following = needed | frozenset(kept)
            yield from self._load_counts(order, spools, following, (*counts, len(needed - loaded)))

    # --- Times -----------------------------------------------------------------------------------

    def _timelines(self, order: _Order, loading: _Loading) -> Iterator[_Leaf]:
        active = self._problem.active[0] if self._problem.active else None
        finish = self._start

        if active is not None and active.finish_at is not None:
            finish = max(finish, to_seconds(active.finish_at))

        first = _Partial((), active.run_id if active else None, finish, 0, frozenset())

        yield from self._continue(order, loading, 0, first)

    def _continue(
        self, order: _Order, loading: _Loading, index: int, partial: _Partial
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
        lead = loading.per_run[index] * self._problem.allowances.loading_s

        if partial.on_bed is None:
            free = [(partial, partial.finish)]
        else:
            free = [
                (self._after_removal(partial, block), block[1])
                for block in self._removals(partial, self._ahead, self._pinned_windows)
            ]

        for ready_partial, ready in free:
            for start, window in self._starts(run, ready_partial, ready, lead):
                end = start + (run.duration_s or 0)
                night = self._problem.rules.prefer_daytime_finish and self._asleep(end, end)
                following = _Partial(
                    removed=ready_partial.removed,
                    on_bed=run.id,
                    finish=end,
                    nights=ready_partial.nights + int(night),
                    windows=ready_partial.windows | {window},
                )

                yield from self._continue(order, loading, index + 1, following)

    def _is_beaten(self, partial: _Partial) -> bool:
        late = self._late(partial)

        if late is None:
            return True

        return self._bound is not None and (late, partial.nights, partial.finish) > self._bound

    def _late(self, partial: _Partial) -> int | None:
        """Seconds late with the runs removed so far, None when a hard deadline is missed."""
        removed = dict(partial.removed)
        late = 0

        for deadline in self._problem.deadlines:
            ends = [removed[run_id] for run_id in deadline.run_ids if run_id in removed]
            over = max(ends, default=0) - to_seconds(deadline.at)

            if over > 0 and deadline.hard:
                return None

            late += max(0, over)

        return late

    def _after_removal(self, partial: _Partial, block: _Block) -> _Partial:
        _, end, window = block

        return _Partial(
            removed=(*partial.removed, (partial.on_bed or "", end)),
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
        reviewed = self._reviewed_at(run, partial)
        pin = self._pins.get(run.id)
        tried = 0

        for index, window in enumerate(self._calendar.windows):
            if window.end < ready or (tried >= self._ahead and index not in self._pinned_windows):
                continue

            extra = [reviewed, *(sleep.end - duration for sleep in self._calendar.sleeps)]
            extra += [] if pin is None else [pin]
            works = False

            for start in self._moments(window.begin + lead, window.end, ready + lead, extra):
                if start < reviewed or (pin is not None and start != pin):
                    continue

                if self._no_swaps(run.id) and self._asleep(start - lead, start):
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
        moments = {earliest, *extra, *(sleep.end for sleep in self._calendar.sleeps)}

        return sorted(moment for moment in moments if earliest <= moment <= end)

    def _reviewed_at(self, run: Run, partial: _Partial) -> int:
        removed = dict(partial.removed)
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

    # --- Nights ----------------------------------------------------------------------------------

    def _asleep(self, begin: int, end: int) -> bool:
        return any(sleep.begin < end and begin < sleep.end for sleep in self._calendar.sleeps)

    def _no_swaps(self, run_id: str | None) -> bool:
        own = next((run.no_overnight_swaps for run in self._problem.runs if run.id == run_id), None)

        return self._problem.rules.no_overnight_swaps if own is None else own

    def _no_running(self, run: Run) -> bool:
        own = run.no_overnight_running

        return self._problem.rules.no_overnight_running if own is None else own
