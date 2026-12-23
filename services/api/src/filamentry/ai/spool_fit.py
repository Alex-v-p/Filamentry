"""Whether each plate fits on one of the remaining spools. A check, not a plan.

The planner owns schedules and allocation. This answers the narrower question "which plate does
not fit, and by how much at least" from the current balances.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from filamentry.ai.answers import Shortfall
from filamentry.core.quantities import ceil_grams
from filamentry.imports.contracts import ChannelRequirement, PlateRequirement
from filamentry.spools.contracts import SpoolStock

# ASSUMPTION(plan-margin): the default margin per plate and channel; a schedule revision may differ.
MARGIN_FACTOR = Decimal("1.08")
MARGIN_FIXED_G = Decimal(3)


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

    remaining = {
        spool.spool_id: spool.available_g for spool in stock if spool.available_g is not None
    }
    spools = {spool.spool_id: spool for spool in stock}
    shortfalls: list[Shortfall] = []

    # The largest plates choose first; each takes the smallest spool that still holds it.
    for need in sorted(needs, key=lambda item: item.grams, reverse=True):
        candidates = [key for key in remaining if _matches(spools[key], need)]
        fitting = [key for key in candidates if remaining[key] >= need.grams]

        if fitting:
            chosen = min(fitting, key=lambda key: remaining[key])
            remaining[chosen] -= need.grams
            continue

        best = max(candidates, key=lambda key: remaining[key], default=None)
        available = None if best is None else remaining[best]
        full = None if best is None else spools[best].available_g
        shortfalls.append(
            Shortfall(
                plate_id=need.plate.plate_id,
                plate_name=need.plate.name,
                channel=need.channel.channel,
                material=need.material,
                colour_name=need.channel.colour_name,
                needed_g=need.grams,
                best_spool=None if best is None else spools[best].label,
                available_g=available,
                shortfall_g=need.grams - (available or Decimal(0)),
                after_other_plates=full is not None and full >= need.grams,
            )
        )

    return shortfalls, gaps
