"""How much filament a plate holds back: ``ceil(grams x factor + fixed)`` per plate and channel."""

from dataclasses import dataclass
from decimal import Decimal

from filamentry.core.quantities import ceil_grams
from filamentry.planner.engine.types import ChannelNeed, FilamentMatch


@dataclass(frozen=True)
class ReservePolicy:
    factor: Decimal = Decimal("1.08")
    fixed_g: Decimal = Decimal(3)


DEFAULT_RESERVE = ReservePolicy()


def reserve_grams(grams: Decimal | None, policy: ReservePolicy = DEFAULT_RESERVE) -> Decimal | None:
    """Unknown grams give an unknown reserve. A channel that is known to use nothing holds nothing."""
    if grams is None:
        return None

    if grams == 0:
        return Decimal(0)

    return ceil_grams(grams * policy.factor + policy.fixed_g)


def channel_need(
    channel: int,
    material: str | None,
    colour: str | None,
    grams: Decimal | None,
    *,
    policy: ReservePolicy = DEFAULT_RESERVE,
    alternatives: tuple[FilamentMatch, ...] = (),
    allow_spool_switch: bool | None = None,
) -> ChannelNeed:
    return ChannelNeed(
        channel=channel,
        material=material,
        colour=colour,
        grams=grams,
        reserve_g=reserve_grams(grams, policy),
        alternatives=alternatives,
        allow_spool_switch=allow_spool_switch,
    )
