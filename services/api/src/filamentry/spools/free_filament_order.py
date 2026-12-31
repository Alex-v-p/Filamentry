"""One print compared with the anchor: what the last absolute amount already contains of it.

Part of the rule in ``free_filament``.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum, auto

from filamentry.spools.free_filament_types import (
    Anchor,
    Change,
    HoldPhase,
    PrintOnSpool,
    UsedStretch,
)


def total_grams(grams: Iterable[Decimal | None]) -> Decimal:
    """The sum of the known amounts. The caller has already dealt with the unknown ones."""
    return sum((amount for amount in grams if amount is not None), Decimal(0))


class Order(Enum):
    BEFORE_ANCHOR = auto()  # the anchor already contains it
    AROUND_ANCHOR = auto()  # it lies, or may lie, on both sides
    AFTER_ANCHOR = auto()


@dataclass(frozen=True)
class JudgedPrint:
    on_spool: PrintOnSpool
    order: Order
    # Confirmed use that surely came off after the anchor.
    came_off: tuple[UsedStretch, ...]
    # Confirmed use of which nobody knows how much the anchor already contains.
    unsplit: tuple[UsedStretch, ...]
    # Confirmed as "Don't know yet", and not already in the anchor.
    unknown_use: tuple[UsedStretch, ...]

    @property
    def unsplit_g(self) -> Decimal:
        return total_grams(stretch.grams for stretch in self.unsplit)

    @property
    def grams_unknown(self) -> bool:
        return bool(self.unknown_use)

    @property
    def is_unconfirmed(self) -> bool:
        return self.on_spool.used is None

    @property
    def is_settled(self) -> bool:
        """Everything that came off after the anchor has a number."""
        return not self.is_unconfirmed and not self.grams_unknown

    def still_reserves(self, channel: int | None) -> bool:
        """Whether what was reserved for this colour is still held."""
        if self.is_unconfirmed:
            return True

        return any(
            not stretch.reservation_ended and _may_be_same_colour(stretch.channel, channel)
            for stretch in self.unknown_use
        )

    @property
    def is_in_anchor(self) -> bool:
        return self.is_unconfirmed and self.order == Order.BEFORE_ANCHOR

    @property
    def weighed_during(self) -> bool:
        return self.is_unconfirmed and self.order == Order.AROUND_ANCHOR

    @property
    def phase(self) -> HoldPhase:
        if self.grams_unknown:
            return HoldPhase.GRAMS_UNKNOWN

        return HoldPhase.RUNNING if self.on_spool.ended_by is None else HoldPhase.ENDED


def judge(on_spool: PrintOnSpool, anchor: Anchor | None) -> JudgedPrint:
    def order_of(began_at: datetime | None, ended_at: datetime | None) -> Order:
        return _order(began_at, _end_for_this_spool(on_spool, ended_at), anchor)

    used = [
        (stretch, order_of(stretch.began_at, stretch.ended_at)) for stretch in on_spool.used or ()
    ]

    return JudgedPrint(
        on_spool=on_spool,
        order=order_of(on_spool.began_at, on_spool.ended_by),
        came_off=tuple(
            stretch
            for stretch, order in used
            if order == Order.AFTER_ANCHOR and stretch.grams is not None
        ),
        unsplit=tuple(
            stretch
            for stretch, order in used
            if order == Order.AROUND_ANCHOR and stretch.grams is not None
        ),
        unknown_use=tuple(
            stretch
            for stretch, order in used
            if stretch.grams is None and order != Order.BEFORE_ANCHOR
        ),
    )


def comes_after(change: Change, anchor: Anchor) -> bool:
    """Whether the anchor doesn't contain this change yet.

    At the same moment the one that was saved last counts. That is common on a sample spool: the
    clock of the recording stands still between two steps (D9, "Which clock").
    """
    if change.changed_at != anchor.placed_at or change.saved_at is None or anchor.saved_at is None:
        return change.changed_at > anchor.placed_at

    return change.saved_at > anchor.saved_at


def _may_be_same_colour(one: int | None, other: int | None) -> bool:
    return one is None or other is None or one == other


def _order(began_at: datetime | None, ended_at: datetime | None, anchor: Anchor | None) -> Order:
    if anchor is None:
        return Order.AFTER_ANCHOR

    if ended_at is not None and ended_at <= anchor.placed_at:
        return Order.BEFORE_ANCHOR

    if began_at is not None and began_at >= anchor.placed_at:
        return Order.AFTER_ANCHOR

    return Order.AROUND_ANCHOR


def _end_for_this_spool(on_spool: PrintOnSpool, ended_at: datetime | None) -> datetime | None:
    """ "After it ended" stands until the printer turns out to have been printing after it."""
    said = on_spool.said_ended_before
    seen = on_spool.seen_running_until

    if said is None or (seen is not None and seen > said):
        return ended_at

    return said if ended_at is None else min(said, ended_at)
