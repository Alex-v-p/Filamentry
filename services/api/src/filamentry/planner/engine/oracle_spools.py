"""Every division over spools and every choice of what stays in the slots, for the oracle."""

from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from itertools import combinations, product

from filamentry.planner.engine.matching import is_accepted
from filamentry.planner.engine.types import ChannelNeed, PlanningProblem, Run, Spool

type Order = tuple[Run, ...]


@dataclass(frozen=True)
class Loading:
    """How many spools go in before each run of an order, and how good the spools are."""

    per_run: tuple[int, ...]
    loads: int
    leftovers: int
    leftovers_first: bool
    moved_places: int
    moved_spools: int
    order: tuple[int, ...]

    @property
    def rank(self) -> tuple[int, int, int, int, tuple[int, ...]]:
        if self.leftovers_first:
            return (
                self.loads,
                self.leftovers,
                self.moved_places,
                self.moved_spools,
                self.order,
            )

        return (
            self.loads,
            self.moved_places,
            self.moved_spools,
            self.leftovers,
            self.order,
        )


class SpoolPlans:
    def __init__(self, problem: PlanningProblem) -> None:
        self._problem = problem
        self._printer = problem.printers[0]

    def loadings_for(self, order: Order) -> list[Loading]:
        rules = self._problem.rules
        planned = {run.id for run in order}
        in_use = sorted(self._problem.accepted, key=lambda item: item.place)
        still_there = [item.run_id for item in in_use if item.run_id in planned]
        accepted = {run_id: place for place, run_id in enumerate(still_there, start=1)}
        moved = sum(accepted.get(run.id, n) != n for n, run in enumerate(order, start=1))
        ranks = tuple(run.rank for run in order)

        loadings = {
            Loading(
                per_run,
                loads=sum(per_run) if rules.fewer_loads else 0,
                leftovers=leftovers if rules.avoid_leftovers else 0,
                leftovers_first=rules.leftovers_first,
                moved_places=moved,
                moved_spools=moved_spools,
                order=ranks,
            )
            for spools, leftovers, moved_spools in self._allocations(order)
            for per_run in self._load_counts(order, spools, self._loaded(), ())
        }

        if self._problem.allowances.loading_s == 0:
            # Loads take no time: only the total counts, so the best one is enough.
            return sorted(loadings, key=lambda item: (item.rank, item.per_run))[:1]

        return sorted(loadings, key=lambda item: (item.rank, item.per_run))

    def _allocations(self, order: Order) -> Iterator[tuple[dict[str, frozenset[str]], int, int]]:
        """Per run its spools, with the small leftovers and the runs on another spool than now."""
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
            for_new = {spool.id: spool.new_g for spool in self._problem.spools}
            spools: dict[str, set[str]] = {run.id: set() for run in order}
            lines: dict[tuple[str, int], str] = {}

            for (run, need), spool in zip(needs, chosen, strict=True):
                reserved[spool.id] -= need.reserve_g or Decimal(0)
                expected[spool.id] -= need.grams or Decimal(0)
                spools[run.id].add(spool.id)
                lines[(run.id, need.channel)] = spool.id
                limit = for_new[spool.id]

                if limit is not None and not self._is_held(run, need, spool):
                    for_new[spool.id] = limit - (need.reserve_g or Decimal(0))

            if min(reserved.values()) < 0 or any(left < 0 for left in for_new.values() if left):
                continue

            small = self._problem.rules.unusable_below_g
            moved = {
                item.run_id
                for item in self._problem.accepted
                for channel, spool_id in item.spools
                if lines.get((item.run_id, channel), spool_id) != spool_id
            }

            yield (
                {run_id: frozenset(used) for run_id, used in spools.items()},
                sum(1 for left in expected.values() if 0 < left < small),
                len(moved),
            )

    @staticmethod
    def _is_held(run: Run, need: ChannelNeed, spool: Spool) -> bool:
        return any(
            line.run_id == run.id
            and line.channel == need.channel
            and line.grams >= (need.reserve_g or Decimal(0))
            for line in spool.held
        )

    def _loaded(self) -> frozenset[str]:
        return frozenset(item.spool_id for item in self._printer.loaded)

    def _load_counts(
        self,
        order: Order,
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
