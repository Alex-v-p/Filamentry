"""Whether each plate fits on one of the remaining spools. A check, not a plan.

The planner owns schedules and allocation. This answers the narrower question "which plate does
not fit, and by how much at least" from the current balances. A shortfall is only stated when
it is proven: every way of dividing the plates over the spools was tried.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import cast

from filamentry.ai.answers import Shortfall
from filamentry.core.quantities import ceil_grams
from filamentry.imports.contracts import ChannelRequirement, PlateRequirement
from filamentry.spools.contracts import SpoolStock

# ASSUMPTION(plan-margin): the default margin per plate and channel; a schedule revision may differ.
MARGIN_FACTOR = Decimal("1.08")
MARGIN_FIXED_G = Decimal(3)
# Placements tried per material before the answer is "could not be determined".
SEARCH_LIMIT = 100_000


def with_margin(grams: Decimal) -> Decimal:
    return ceil_grams(grams * MARGIN_FACTOR + MARGIN_FIXED_G)


@dataclass(frozen=True)
class _Need:
    plate: PlateRequirement
    channel: ChannelRequirement
    material: str
    grams: Decimal


def _matches(spool: SpoolStock, need: _Need) -> bool:
    if spool.material.casefold() != need.material.casefold():
        return False

    wanted = need.channel.colour_name

    return wanted is None or (spool.colour_name or "").casefold() == wanted.casefold()


def check(
    plates: Sequence[PlateRequirement], stock: Sequence[SpoolStock]
) -> tuple[list[Shortfall], list[str]]:
    needs: list[_Need] = []
    gaps: list[str] = []

    for plate in plates:
        # It cannot be planned as it is, so its grams say nothing about this job.
        if plate.holds_older_version:
            gaps.append(f"{plate.name}: holds an older version of a part, so it was not checked.")
            continue

        if not plate.channels:
            gaps.append(f"{plate.name}: no material estimate, so it was not checked.")

        for channel in plate.channels:
            if channel.grams is None or channel.material is None:
                gaps.append(
                    f"{plate.name}: grams or material unknown for channel {channel.channel}."
                )
                continue

            needs.append(_Need(plate, channel, channel.material, with_margin(channel.grams)))

    unknown = [spool.label for spool in stock if spool.available_g is None]

    if unknown:
        gaps.append(f"Amount unknown, so left out: {', '.join(sorted(unknown))}.")

    known = [spool for spool in stock if spool.available_g is not None]
    shortfalls: list[Shortfall] = []
    materials: dict[str, list[_Need]] = {}

    # Different materials never compete for a spool, so each is searched on its own.
    for need in sorted(needs, key=lambda item: item.grams, reverse=True):
        matching = [spool for spool in known if _matches(spool, need)]
        best = max(matching, key=_available, default=None)

        # Larger than every matching spool: certain, whatever the other plates do.
        if best is None or _available(best) < need.grams:
            available = None if best is None else _available(best)
            shortfalls.append(
                _shortfall(need, best, available, need.grams - (available or Decimal(0)))
            )
            continue

        materials.setdefault(need.material.casefold(), []).append(need)

    for group in materials.values():
        placements = _best_placement(group, known)

        if placements is None:
            gaps.append(
                f"{group[0].material}: it could not be determined whether these plates fit "
                "together on the remaining spools."
            )
            continue

        for need, spool, left in placements:
            if left < need.grams:
                available = max(left, Decimal(0))
                shortfalls.append(
                    _shortfall(need, spool, available, need.grams - available, shared=True)
                )

    return shortfalls, gaps


def _available(spool: SpoolStock) -> Decimal:
    """Only for the spools with a known amount; the others were left out before."""
    return cast(Decimal, spool.available_g)


def _shortfall(
    need: _Need,
    spool: SpoolStock | None,
    available: Decimal | None,
    missing: Decimal,
    *,
    shared: bool = False,
) -> Shortfall:
    return Shortfall(
        plate_id=need.plate.plate_id,
        plate_name=need.plate.name,
        channel=need.channel.channel,
        material=need.material,
        colour_name=need.channel.colour_name,
        needed_g=need.grams,
        best_spool=None if spool is None else spool.label,
        available_g=available,
        shortfall_g=missing,
        after_other_plates=shared,
    )


type _Placement = tuple[_Need, SpoolStock, Decimal]  # the Decimal: grams left before this plate


def _best_placement(needs: list[_Need], stock: list[SpoolStock]) -> list[_Placement] | None:
    """The division of the plates over the spools that lacks the fewest grams in total.

    Exact backtracking, largest plate first. None when the search limit was reached before a
    division without any shortfall was found, because the minimum is then not proven.
    """
    remaining = {spool.spool_id: _available(spool) for spool in stock}
    total_needed = sum((need.grams for need in needs), Decimal(0))
    capacity = sum(
        (_available(spool) for spool in stock if any(_matches(spool, need) for need in needs)),
        Decimal(0),
    )
    # No division can lack less than this.
    at_least = max(total_needed - capacity, Decimal(0))
    best: list[_Placement] | None = None
    best_missing: Decimal | None = None
    current: list[_Placement] = []
    steps = 0

    def place(position: int, missing: Decimal) -> None:
        nonlocal best, best_missing, steps

        if best_missing is not None and (missing >= best_missing or best_missing == at_least):
            return

        if position == len(needs):
            best, best_missing = list(current), missing
            return

        steps += 1

        if steps > SEARCH_LIMIT:
            return

        need = needs[position]
        candidates = [spool for spool in stock if _matches(spool, need)]
        # Spools that hold the plate first, the smallest of them before larger ones.
        candidates.sort(
            key=lambda spool: (remaining[spool.spool_id] < need.grams, remaining[spool.spool_id])
        )
        tried: set[tuple[Decimal, str]] = set()

        for spool in candidates:
            left = remaining[spool.spool_id]
            alike = (left, (spool.colour_name or "").casefold())

            # An equal spool in the same colour leads to the same results.
            if alike in tried:
                continue

            tried.add(alike)
            added = max(need.grams - max(left, Decimal(0)), Decimal(0))
            remaining[spool.spool_id] = left - need.grams
            current.append((need, spool, left))
            place(position + 1, missing + added)
            current.pop()
            remaining[spool.spool_id] = left

    place(0, Decimal(0))

    if steps > SEARCH_LIMIT and best_missing != at_least:
        return None

    return best
