"""How much filament a plate holds back per channel, by the formula in ``spools/margin.py``."""

from decimal import Decimal

from filamentry.planner.engine.types import ChannelNeed, FilamentMatch, ReservePolicy
from filamentry.spools.margin import with_margin

DEFAULT_RESERVE = ReservePolicy()


def reserve_grams(grams: Decimal | None, policy: ReservePolicy = DEFAULT_RESERVE) -> Decimal | None:
    """Unknown grams give an unknown reserve. A channel that uses nothing holds nothing."""
    return None if grams is None else with_margin(grams, policy.factor, policy.fixed_g)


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
