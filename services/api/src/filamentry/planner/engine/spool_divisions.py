"""The divisions over spools that a search compares, with the one of the accepted plan first."""

from collections.abc import Sequence
from dataclasses import replace

from filamentry.planner.engine.material import Allocation, AllocationSearch, Need
from filamentry.planner.engine.meter import Meter
from filamentry.planner.engine.prepare import Prepared


def spool_divisions(
    prepared: Prepared, needs: Sequence[Need], limit: int, meter: Meter
) -> tuple[list[Allocation], bool]:
    """Up to ``limit`` divisions, and whether these are all there are.

    There can be far more than anybody can compare. The one the owner accepted is then among them,
    so that spools never change because it wasn't looked at.
    """
    in_use = _as_accepted(prepared, needs, meter)
    search = AllocationSearch(needs, prepared.capacities, meter)
    found = list(search.solutions(limit))

    if in_use is not None and in_use not in found:
        found = [in_use, *found[: limit - 1]]

    return found, search.complete


def _as_accepted(prepared: Prepared, needs: Sequence[Need], meter: Meter) -> Allocation | None:
    """Every line on its accepted spool, and new ones where they fit. None when that can't be."""
    accepted = {
        (item.run_id, channel): prepared.spool_index.get(spool_id)
        for item in prepared.problem.accepted
        for channel, spool_id in item.spools
    }

    if not accepted:
        return None

    kept: list[Need] = []

    for need in needs:
        spool = accepted.get(need.key)

        if need.key in accepted:
            need = replace(need, spools=tuple(one for one in need.spools if one == spool))

        kept.append(need)

    # Lines that keep their spool leave little to choose, but new ones may not use up all steps.
    search = AllocationSearch(kept, prepared.capacities, meter.part(meter.remaining // 4))

    return next(search.solutions(1), None)
