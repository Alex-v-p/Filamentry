"""How much planned prints can have of one spool, with what they hold there already."""

from collections.abc import Collection
from decimal import Decimal
from uuid import UUID

from filamentry.spools.planning_stock import PlanningStock

_ZERO = Decimal(0)

# A planned print with one of its colours.
type RunChannel = tuple[UUID, int]


def held_by(stock: PlanningStock, lines: Collection[RunChannel]) -> Decimal:
    """What is really reserved for them on this spool now, whatever their plan says."""
    return sum(
        (one.grams for one in stock.held if (one.planned_run_id, one.channel or 1) in lines),
        _ZERO,
    )


def room_for(
    stock: PlanningStock, lines: Collection[RunChannel], *, wanted_by_others_g: Decimal
) -> Decimal | None:
    """What these lines can have together. None: nobody knows how much is on the spool.

    ``stock`` was read as if every planned print gave back what it holds, so the others are taken
    off again. What the others ask beyond that (``wanted_by_others_g``) only lowers what would be
    new for these lines, never what they hold.
    """
    if stock.available_g is None:
        return None

    own_g = held_by(stock, lines)
    others_g = sum((one.grams for one in stock.held), _ZERO) - own_g
    # Before anything is cut off at 0: a spool with less on it than is reserved has no room for
    # the whole reservation.
    on_spool_g = max(stock.available_g - others_g, _ZERO)
    new_g = on_spool_g - own_g

    if stock.new_g is not None:
        new_g = min(new_g, stock.new_g)

    return min(on_spool_g, own_g + max(new_g - wanted_by_others_g, _ZERO))
