"""What a plate holds back of each filament: ``ceil(grams x factor + fixed)``. Pure.

The one place with this formula: the planner reserves by it for a plate, and this module holds the
linked estimate of a print outside the plan by it.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

from filamentry.core.quantities import ceil_grams

DEFAULT_FACTOR = Decimal("1.08")
DEFAULT_FIXED_G = Decimal(3)


def with_margin(
    grams: Decimal, factor: Decimal = DEFAULT_FACTOR, fixed_g: Decimal = DEFAULT_FIXED_G
) -> Decimal:
    """A filament that uses nothing holds nothing."""
    return Decimal(0) if grams == 0 else ceil_grams(grams * factor + fixed_g)


@dataclass(frozen=True)
class SpareFilament:
    """How much more than the estimate a print holds back."""

    factor: Decimal = DEFAULT_FACTOR
    fixed_g: Decimal = DEFAULT_FIXED_G

    def of(self, grams: Decimal) -> Decimal:
        return with_margin(grams, self.factor, self.fixed_g)


@dataclass(frozen=True)
class SpareWanted:
    """``now``: by the present settings, for prints outside the plan. ``of_plan``: per planned
    print, by the settings that its accepted plan was made with."""

    now: SpareFilament = field(default_factory=SpareFilament)
    of_plan: Mapping[UUID, SpareFilament] = field(default_factory=dict)

    def of_print(self, planned_run_id: UUID | None) -> SpareFilament:
        return self.now if planned_run_id is None else self.of_plan.get(planned_run_id, self.now)
