"""What a plate holds back of each filament: ``ceil(grams x factor + fixed)``. Pure.

The one place with this formula: the planner reserves by it for a plate, and this module holds the
linked estimate of a print outside the plan by it.
"""

from decimal import Decimal

from filamentry.core.quantities import ceil_grams

DEFAULT_FACTOR = Decimal("1.08")
DEFAULT_FIXED_G = Decimal(3)


def with_margin(
    grams: Decimal, factor: Decimal = DEFAULT_FACTOR, fixed_g: Decimal = DEFAULT_FIXED_G
) -> Decimal:
    """A filament that uses nothing holds nothing."""
    return Decimal(0) if grams == 0 else ceil_grams(grams * factor + fixed_g)
