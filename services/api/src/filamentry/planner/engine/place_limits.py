"""Pinned places that no order can respect, whatever the times are."""

from collections.abc import Collection

from filamentry.planner.engine.prepare import Prepared
from filamentry.planner.engine.run_rules import order_pairs
from filamentry.planner.engine.types import Blocker, BlockerKind


def place_blockers(prepared: Prepared, run_ids: Collection[str]) -> list[Blocker]:
    """The first pin that cannot hold: the others can become possible once that run is out."""
    dated = set(run_ids) - prepared.undated
    places = prepared.places(run_ids)
    pinned = {pin.run_id: pin.place for pin in prepared.problem.place_pins}
    taken: dict[int, str] = {}

    for run_id in sorted(places, key=lambda run_id: (places[run_id], prepared.by_rank[run_id])):
        place = places[run_id]
        first = 1 + len(_related(prepared, run_id, dated, before=True))
        last = len(dated) - len(_related(prepared, run_id, dated, before=False))

        if place in taken or not first <= place <= last:
            possible = min(max(place, first), last) if place not in taken else None

            return [
                Blocker(
                    BlockerKind.PLACE_PIN,
                    (run_id,),
                    place=pinned[run_id],
                    possible_place=possible,
                )
            ]

        taken[place] = run_id

    return []


def _related(prepared: Prepared, run_id: str, dated: set[str], *, before: bool) -> set[str]:
    """The planned runs that always come before this one, or always after it."""
    pairs = set(order_pairs(prepared.problem))
    pairs |= {(first, later) for later in dated for first in prepared.waits_for[later]}
    found: set[str] = set()
    queue = [run_id]

    while queue:
        current = queue.pop()

        for first, later in pairs:
            here, there = (later, first) if before else (first, later)

            if here == current and there in dated and there not in found:
                found.add(there)
                queue.append(there)

    return found
