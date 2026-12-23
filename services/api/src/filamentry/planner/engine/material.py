"""Dividing runs over spools: capacity is per physical spool, never per colour in total.

Weights are whole milligrams here, so the search works on exact integers.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from enum import Enum
from itertools import combinations
from typing import NamedTuple

from filamentry.planner.engine.meter import Meter

_MOST_SPOOLS_PER_CHANNEL = 4


def to_mg_up(grams: Decimal) -> int:
    return int((grams * 1000).to_integral_value(rounding=ROUND_CEILING))


def to_mg_down(grams: Decimal) -> int:
    return int((grams * 1000).to_integral_value(rounding=ROUND_FLOOR))


def to_grams(milligrams: int) -> Decimal:
    grams = Decimal(milligrams) / 1000

    return grams.quantize(Decimal(1)) if milligrams % 1000 == 0 else grams


class Portion(NamedTuple):
    spool: int
    reserve_mg: int


@dataclass(frozen=True)
class Need:
    """One channel of one run. ``spools`` are positions in the list of capacities."""

    run_id: str
    channel: int
    reserve_mg: int
    estimate_mg: int
    spools: tuple[int, ...]
    may_switch: bool
    most_spools: int  # channels of the largest printer that can take the run

    @property
    def key(self) -> tuple[str, int]:
        return (self.run_id, self.channel)


type Allocation = dict[tuple[str, int], tuple[Portion, ...]]


class Fit(Enum):
    FITS = "fits"
    IMPOSSIBLE = "impossible"
    UNDECIDED = "undecided"  # the budget ran out


def _hardest_first(needs: Sequence[Need]) -> list[Need]:
    """Needs that may switch spools come last: they can use up whatever is left."""
    return sorted(needs, key=lambda n: (n.may_switch, len(n.spools), -n.reserve_mg, n.key))


def components(needs: Sequence[Need]) -> list[list[Need]]:
    """Groups of needs that share spools, directly or through others. Groups are independent."""
    groups: list[tuple[set[int], list[Need]]] = []

    for need in sorted(needs, key=lambda n: n.key):
        spools = set(need.spools)
        members = [need]
        separate: list[tuple[set[int], list[Need]]] = []

        for group_spools, group in groups:
            if group_spools & spools:
                spools |= group_spools
                members = group + members
            else:
                separate.append((group_spools, group))

        groups = [*separate, (spools, members)]

    return [members for _, members in groups]


def overcommitted(needs: Sequence[Need], capacities: Sequence[int]) -> bool:
    """A quick proof that needs cannot fit: they ask more than all their spools hold together."""
    choices = {frozenset(need.spools) for need in needs}
    unions = choices | {a | b for a, b in combinations(choices, 2)}

    if choices:
        unions.add(frozenset().union(*choices))

    for spools in unions:
        asked = sum(need.reserve_mg for need in needs if spools.issuperset(need.spools))

        if asked > sum(capacities[spool] for spool in spools):
            return True

    return False


class AllocationSearch:
    """Depth-first search over whole-spool choices, remembering which leftovers lead nowhere."""

    def __init__(self, needs: Sequence[Need], capacities: Sequence[int], meter: Meter) -> None:
        self._needs = _hardest_first(needs)
        self._capacities = tuple(capacities)
        self._meter = meter
        self._dead_ends: set[tuple[int, tuple[int, ...]]] = set()
        # With spool switches or shared channels a dead end depends on more than the leftovers.
        run_ids = [need.run_id for need in needs]
        self._may_remember = len(set(run_ids)) == len(run_ids) and not any(
            need.may_switch for need in needs
        )
        self.complete = True

    def solutions(self, limit: int) -> Iterator[Allocation]:
        """Up to ``limit`` allocations. ``complete`` is False when some were not looked at."""
        found = 0

        for allocation in self._search(0, list(self._capacities), {}):
            if found == limit:
                self.complete = False
                return

            found += 1
            yield allocation

    def _search(self, index: int, left: list[int], chosen: Allocation) -> Iterator[Allocation]:
        if index == len(self._needs):
            yield dict(chosen)
            return

        state = (index, tuple(left))

        if state in self._dead_ends:
            return

        if not self._meter.spend():
            self.complete = False
            return

        need = self._needs[index]
        found = False

        for portions in self._choices(need, left, chosen):
            for spool, amount in portions:
                left[spool] -= amount

            chosen[need.key] = portions

            for allocation in self._search(index + 1, left, chosen):
                found = True
                yield allocation

            del chosen[need.key]

            for spool, amount in portions:
                left[spool] += amount

        if not found and self._may_remember and not self._meter.exhausted:
            self._dead_ends.add(state)

    def _choices(
        self, need: Need, left: list[int], chosen: Allocation
    ) -> Iterator[tuple[Portion, ...]]:
        """Whole spools first, the tightest fit in front so that large remainders stay large."""
        used_by_run = {
            portion.spool
            for (run_id, _), portions in chosen.items()
            if run_id == need.run_id
            for portion in portions
        }
        fitting = [spool for spool in need.spools if left[spool] >= need.reserve_mg]

        for spool in sorted(fitting, key=lambda s: (left[s], s)):
            if len(used_by_run | {spool}) <= need.most_spools:
                yield (Portion(spool, need.reserve_mg),)

        if need.may_switch:
            yield from self._split_choices(need, left, used_by_run)

    def _split_choices(
        self, need: Need, left: list[int], used_by_run: set[int]
    ) -> Iterator[tuple[Portion, ...]]:
        """Empty every spool but the last: that keeps the remainder in one piece."""
        with_filament = [spool for spool in need.spools if left[spool] > 0]
        most = min(_MOST_SPOOLS_PER_CHANNEL, len(with_filament))

        for size in range(2, most + 1):
            for group in combinations(with_filament, size):
                if len(used_by_run | set(group)) > need.most_spools:
                    continue

                for last in group:
                    emptied = [spool for spool in group if spool != last]
                    remainder = need.reserve_mg - sum(left[spool] for spool in emptied)

                    if 0 < remainder <= left[last]:
                        drained = [Portion(spool, left[spool]) for spool in emptied]
                        yield (*drained, Portion(last, remainder))


def check_fit(needs: Sequence[Need], capacities: Sequence[int], meter: Meter) -> Fit:
    """Whether all needs fit together. Independent groups are checked one by one."""
    verdict = Fit.FITS

    for group in components(needs):
        if any(not need.spools for need in group) or overcommitted(group, capacities):
            return Fit.IMPOSSIBLE

        search = AllocationSearch(group, capacities, meter)

        if next(search.solutions(1), None) is not None:
            continue

        if search.complete:
            return Fit.IMPOSSIBLE

        verdict = Fit.UNDECIDED

    return verdict


def least_on_spool(
    needs: Sequence[Need], capacities: Sequence[int], target: int, meter: Meter
) -> int | None:
    """The least one spool must hold for everything to fit, if that spool could be any size.

    None when even a spool of any size does not help, or when the budget ran out.
    """
    ordered = _hardest_first(needs)
    seen: dict[tuple[int, tuple[int, ...]], int] = {}
    left = list(capacities)
    left[target] = 0
    best: int | None = None

    def search(index: int, on_target: int) -> None:
        nonlocal best

        if best is not None and on_target >= best:
            return

        if index == len(ordered):
            best = on_target
            return

        state = (index, tuple(left))
        earlier = seen.get(state)

        if (earlier is not None and earlier <= on_target) or not meter.spend():
            return

        seen[state] = on_target
        need = ordered[index]

        for spool in sorted((s for s in need.spools if s != target), key=lambda s: (left[s], s)):
            if left[spool] >= need.reserve_mg:
                left[spool] -= need.reserve_mg
                search(index + 1, on_target)
                left[spool] += need.reserve_mg

        if target not in need.spools:
            return

        search(index + 1, on_target + need.reserve_mg)

        if need.may_switch:
            others = [spool for spool in need.spools if spool != target and left[spool] > 0]
            emptied = [(spool, left[spool]) for spool in others]
            remainder = need.reserve_mg - sum(amount for _, amount in emptied)

            if emptied and remainder > 0:
                for spool, _ in emptied:
                    left[spool] = 0

                search(index + 1, on_target + remainder)

                for spool, amount in emptied:
                    left[spool] = amount

    search(0, 0)

    return None if meter.exhausted else best
