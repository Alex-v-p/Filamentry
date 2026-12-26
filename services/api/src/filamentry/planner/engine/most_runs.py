"""The most runs that the filament is enough for: needed runs first, then optional ones.

Runs that share spools form a group. For a group that doesn't fit, leaving out one run is tried
first, then two, and so on; between sets of one size the lowest ranks stay. That is exact unless
the budget runs out. Then adding the runs one by one has to do, and the answer is unproven.
"""

from collections.abc import Collection, Iterable
from dataclasses import dataclass
from itertools import combinations

from filamentry.planner.engine.material import Fit, Need, check_fit, components
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared

_LEAST_STEPS = 2_000

# How many runs are left out, and which: the later the first of them, the better.
type _Cost = tuple[int, tuple[int, ...]]


@dataclass(frozen=True)
class MostRuns:
    kept: frozenset[str]
    proven: bool  # no other choice plans more needed runs, or as many with lower ranks


def most_that_fit(
    prepared: Prepared,
    run_ids: Collection[str],
    meter: Meter,
    *,
    must_keep: Collection[str] = (),
) -> MostRuns:
    """``must_keep`` fits together and is kept whatever it costs the others."""
    everything = frozenset(run_ids)
    kept = everything
    proven = True

    # A group with a run that another group left out may fit already, so look at what is kept.
    for group in _groups(prepared, everything):
        members = kept & group

        if not members or _fit(prepared, members, meter) is Fit.FITS:
            continue

        choice = _Choice(prepared, kept, frozenset(must_keep), meter)
        needed = members & prepared.needed
        optional = members - prepared.needed
        gone = choice.least_to_leave_out(needed, beside=members & frozenset(must_keep))
        rest = kept - gone
        gone |= choice.least_to_leave_out(optional & rest, beside=(needed | optional) & rest)
        proven &= choice.proven

        # Something in another group waits for these: together there could be a better choice.
        proven &= gone <= group or group == everything
        kept -= gone

    return MostRuns(kept, proven)


class _Choice:
    """Leaves out as few runs as it can, in one group."""

    def __init__(
        self,
        prepared: Prepared,
        everything: frozenset[str],
        must_keep: frozenset[str],
        meter: Meter,
    ) -> None:
        self.proven = True
        self._prepared = prepared
        self._everything = everything  # without what is left out so far
        self._must_keep = must_keep
        self._meter = meter

    def least_to_leave_out(self, pool: frozenset[str], beside: frozenset[str]) -> frozenset[str]:
        """The runs of ``pool`` to leave out, with all that waits for them. ``beside`` stays when
        it isn't in the pool."""
        fixed = beside - pool
        # A run that doesn't even fit alone is out whatever else is chosen.
        hopeless = {
            run_id
            for run_id in pool - self._must_keep
            if self._fit(fixed | {run_id}) is Fit.IMPOSSIBLE
        }
        gone = self._with_dependents(hopeless)
        self._everything -= gone
        left = pool - gone

        if self._fit(fixed | left) is Fit.FITS:
            return gone

        others = self._search(sorted(left, key=self._by_rank_and_size), fixed)
        self._everything -= others

        return gone | others

    # --- Every set, the best first ---------------------------------------------------------------

    def _search(self, pool: list[str], fixed: frozenset[str]) -> frozenset[str]:
        place = {run_id: index for index, run_id in enumerate(pool)}
        looks = {run_id: self._look(run_id) for run_id in pool}
        impossible: set[object] = set()
        best: frozenset[str] | None = None
        best_cost: _Cost | None = None

        for size in range(self._least_number(pool, fixed), len(pool) + 1):
            if best_cost is not None and size > best_cost[0]:
                break

            # Sets of runs that stay come with the lowest ranks first.
            for staying in combinations(pool, len(pool) - size):
                if not self._meter.spend():
                    self.proven = False
                    return best or self._one_by_one(pool, fixed)

                dropped = self._with_dependents(set(pool) - set(staying))
                cost = self._cost(dropped, place)

                # Not a set of its own when something that stays waits for something that goes.
                is_whole = not dropped & set(staying) and not dropped & self._must_keep

                if not is_whole or (best_cost is not None and cost >= best_cost):
                    continue

                signature = tuple(sorted(looks[run_id] for run_id in staying))

                if signature in impossible:
                    continue

                fit = self._fit(fixed | set(staying))

                if fit is Fit.FITS:
                    best, best_cost = dropped, cost

                    # Nothing but these runs goes, so no set of this size or larger is better.
                    if cost[0] == size:
                        return best
                else:
                    impossible.add(signature)
                    self.proven &= fit is Fit.IMPOSSIBLE

        return best if best is not None else self._with_dependents(set(pool))

    def _cost(self, dropped: frozenset[str], place: dict[str, int]) -> _Cost:
        """Runs outside the pool count too, when they are lost with what they wait for. Among
        needed runs an optional one doesn't count."""
        needed = self._prepared.needed
        counted = dropped & needed if needed & place.keys() else dropped
        places = sorted(place[run_id] for run_id in dropped if run_id in place)

        return (len(counted), tuple(-index for index in places))

    def _least_number(self, pool: list[str], fixed: frozenset[str]) -> int:
        """So many runs have to go at least, by the grams on all their spools together."""
        stock = self._prepared.capacities
        needs = self._prepared.needs(fixed | set(pool))
        spools = {spool for need in needs for spool in need.spools}
        excess = sum(need.reserve_mg for need in needs) - sum(stock.left[s] for s in spools)
        number = 0

        for amount in sorted((_reserve(self._prepared, run_id) for run_id in pool), reverse=True):
            if excess <= 0:
                break

            excess -= amount
            number += 1

        return max(1, number)

    def _look(self, run_id: str) -> tuple[object, ...]:
        """Runs with the same look need the same: what fails with one fails with the other."""
        return tuple(
            (need.reserve_mg, need.spools, need.may_switch, need.most_spools, need.held)
            for need in self._prepared.needs([run_id])
        )

    # --- When there is no budget to try them all -------------------------------------------------

    def _one_by_one(self, pool: list[str], fixed: frozenset[str]) -> frozenset[str]:
        """Lowest ranks first, or smallest first: whichever keeps the most."""
        place = {run_id: index for index, run_id in enumerate(pool)}
        by_size = sorted(pool, key=lambda run_id: (_reserve(self._prepared, run_id), place[run_id]))
        options = [self._add_in_order(order, fixed) for order in (pool, by_size)]

        return min(options, key=lambda dropped: self._cost(dropped, place))

    def _add_in_order(self, order: list[str], fixed: frozenset[str]) -> frozenset[str]:
        kept = set(fixed) | (self._must_keep & set(order))
        waiting = [run_id for run_id in order if run_id not in kept]
        grew = True

        while grew:
            grew = False

            for run_id in list(waiting):
                before = self._prepared.waits_for[run_id] & set(waiting)

                if not before and self._fit(kept | {run_id}) is Fit.FITS:
                    kept.add(run_id)
                    waiting.remove(run_id)
                    grew = True

        return self._with_dependents(waiting)

    # --- Shared ----------------------------------------------------------------------------------

    def _with_dependents(self, run_ids: Iterable[str]) -> frozenset[str]:
        return self._prepared.with_dependents(run_ids) & self._everything

    def _fit(self, run_ids: Collection[str]) -> Fit:
        return _fit(self._prepared, run_ids, self._meter)

    def _by_rank_and_size(self, run_id: str) -> tuple[int, int, str]:
        return (self._prepared.runs[run_id].rank, _reserve(self._prepared, run_id), run_id)


def _groups(prepared: Prepared, run_ids: frozenset[str]) -> list[frozenset[str]]:
    """Runs that share spools. A run in two colours joins the groups of both."""
    owner: dict[str, set[str]] = {}

    for group in components(prepared.needs(run_ids)):
        joined = {need.run_id for need in group}

        for run_id in list(joined):
            joined |= owner.get(run_id, set())

        for run_id in joined:
            owner[run_id] = joined

    unique = {frozenset(group) for group in owner.values()}

    return sorted(unique, key=lambda group: min(prepared.by_rank[run_id] for run_id in group))


def _fit(prepared: Prepared, run_ids: Collection[str], meter: Meter) -> Fit:
    needs: list[Need] = prepared.needs(run_ids)

    # Many questions share one budget, and most are easy. A hard one may not use up the rest.
    return check_fit(
        needs, prepared.capacities, meter.part(max(_LEAST_STEPS, meter.max_steps // 50))
    )


def _reserve(prepared: Prepared, run_id: str) -> int:
    return sum(need.reserve_mg for need in prepared.needs([run_id]))
