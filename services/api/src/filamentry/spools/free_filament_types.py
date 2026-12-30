"""What goes in and out of the rule for free filament. The rule itself is in ``free_filament``.

Everything is about one spool. Grams are exact and None always means unknown. A print stands here
once per spool, however many colours it takes from it, because whether new plates can use the
spool is decided per spool. A reservation is for one colour, and ends when that colour is settled.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

# --- What is known about a spool ----------------------------------------------------------------


class AnchorKind(StrEnum):
    WEIGHED = "weighed"
    # Typed grams ("rough amount", "the number was wrong"), or a weighing with a guessed empty
    # weight.
    ROUGH = "rough"


@dataclass(frozen=True)
class Anchor:
    """The last absolute amount that counts. A weighing that isn't counted is no anchor.

    ``placed_at`` is its place in the history and decides which use it already contains: "before
    the print started" is placed just before that start. ``read_at`` is when it was really
    entered, and only decides how old the reading is.
    """

    net_g: Decimal
    placed_at: datetime
    read_at: datetime
    kind: AnchorKind = AnchorKind.WEIGHED
    # When it was recorded. Decides the order with a ``Change`` at the same place.
    saved_at: datetime | None = None


@dataclass(frozen=True)
class Change:
    """Filament thrown away (below 0) or added (above 0). Use by prints is a ``UsedStretch``.

    ``saved_at`` is when it was recorded; for an undo, when the change that it takes back was.
    """

    grams: Decimal
    changed_at: datetime
    saved_at: datetime | None = None


@dataclass(frozen=True)
class PlannedHold:
    """What an accepted plan reserved here for one colour of one plate, safety margin included.

    ``print_id`` is the print that is printing, or has printed, this plate, also when that print
    uses another spool.
    """

    planned_run_id: UUID
    channel: int | None
    label: str
    reserved_g: Decimal
    estimate_g: Decimal
    print_id: UUID | None = None
    waste_missing: bool = False  # the estimate probably leaves out colour-change waste


@dataclass(frozen=True)
class LinkedEstimate:
    """A current estimate for one colour of a print, where the plan reserved nothing for it here."""

    channel: int | None
    reserved_g: Decimal  # with the same safety margin as a planned plate
    estimate_g: Decimal
    waste_missing: bool = False


@dataclass(frozen=True)
class UsedStretch:
    """Filament that left the spool between two moments, as confirmed by the owner.

    A print usually has one per colour. When the part after a weighing is known it has two, meeting
    at that weighing. ``grams`` None: "Don't know yet". A moment that is None is unknown.
    """

    grams: Decimal | None
    began_at: datetime | None
    ended_at: datetime | None
    is_estimate: bool = False  # accepted from the slicer, not measured or typed
    waste_missing: bool = False
    # The colour, as in ``PlannedHold`` and ``LinkedEstimate``. None: every colour of the print.
    channel: int | None = None
    # Only matters for unknown grams. True: an earlier confirmation, not undone since, had settled
    # this colour on this spool, so its reservation ended and doesn't come back. Whoever reads the
    # facts from the history sets it; ``with_print`` sets it for a correction it is asked about.
    reservation_ended: bool = False
    # The part after a weighing during the print, as the owner entered it.
    follows_weighing: bool = False


@dataclass(frozen=True)
class PrintOnSpool:
    """One real print and this spool.

    ``began_at`` is the start of the print, or the moment this spool joined it after a swap.
    ``ended_by`` is the latest moment it can have ended; None while it runs and while nobody knows
    that it ended. ``seen_running_until`` is the last moment it was certainly running, so both are
    the same after a reported end.

    ``used`` None: not confirmed for this spool, also when the result was saved as "Don't know
    yet" without grams. With grams typed they stand in ``used``, whatever the result is.
    """

    print_id: UUID
    label: str | None
    began_at: datetime | None
    seen_running_until: datetime | None
    ended_by: datetime | None
    # True: every colour it takes from this spool has a current estimate, in the plate's own
    # reservation here or in ``estimates``. False holds the whole spool: no current estimate for
    # this filament, or a spool changed during the print.
    is_estimated: bool = False
    estimates: tuple[LinkedEstimate, ...] = ()
    used: tuple[UsedStretch, ...] | None = None
    # False: the print's spool is unknown and this is one of those it may be. It is then held whole,
    # also once the print is confirmed without its spool, until the spool is chosen or this one is
    # weighed after the print. Its own figures don't become "At most": it may not have been used.
    is_certain: bool = True
    # The owner's answer "After it ended" to the weighing that is now the anchor: its place.
    # It counts for this spool only.
    said_ended_before: datetime | None = None
    # When the last weighing was saved that is kept but not counted, because the owner wasn't sure
    # if this print had started. A counted weighing saved after it answers the question.
    uncounted_weighing_at: datetime | None = None
    # Other records of the same print, merged into this one.
    merged_ids: frozenset[UUID] = frozenset()
    # Those of them that are only a later part of the print.
    later_part_ids: frozenset[UUID] = frozenset()
    # Settled consumption whose physical spool is still unknown.
    unallocated: bool = False

    @property
    def record_ids(self) -> frozenset[UUID]:
        """Every ID under which the owner may have been asked about this print."""
        return self.merged_ids | {self.print_id}

    def __post_init__(self) -> None:
        if self.used is None:
            return

        if not self.is_certain:
            raise ValueError("Confirmed use belongs to a known spool, not to one it may be.")

        if not self.used:
            raise ValueError("Confirmed use needs a line: 0 g, or unknown grams.")

        if any(stretch.grams is not None and stretch.grams < 0 for stretch in self.used):
            raise ValueError("A print cannot use less than 0 g.")


@dataclass(frozen=True)
class SpoolFacts:
    """``anchor`` None: the amount is unknown. The order of the tuples has no meaning."""

    anchor: Anchor | None
    changes: tuple[Change, ...] = ()
    planned: tuple[PlannedHold, ...] = ()
    prints: tuple[PrintOnSpool, ...] = ()

    def __post_init__(self) -> None:
        print_ids = {on_spool.print_id for on_spool in self.prints}

        if len(print_ids) != len(self.prints):
            raise ValueError("A print stands once per spool.")


# --- The answer ---------------------------------------------------------------------------------


class AmountCertainty(StrEnum):
    """How the amount is known. The first that applies, in this order."""

    UNKNOWN = "unknown"
    PROBABLY_EMPTY = "probably_empty"
    AT_MOST = "at_most"
    ROUGH = "rough"
    OLD_READING = "old_reading"
    ESTIMATED = "estimated"
    MEASURED = "measured"


class FreeUnknownUntil(StrEnum):
    PRINT_ENDS = "print_ends"
    PRINT_CONFIRMED = "print_confirmed"
    WEIGHED = "weighed"


class HeldAs(StrEnum):
    RESERVATION = "reservation"
    LINKED_ESTIMATE = "linked_estimate"
    # New plates get nothing, because nobody knows how much the print takes or took.
    WHOLE_SPOOL = "whole_spool"
    # The total of a confirmed print of which the part after the weighing is unknown.
    UNSPLIT_TOTAL = "unsplit_total"


class HoldPhase(StrEnum):
    PLANNED = "planned"
    ON_ANOTHER_SPOOL = "on_another_spool"  # the plate prints, or was printed, from another spool
    RUNNING = "running"  # also when nobody knows whether it ended
    ENDED = "ended"
    GRAMS_UNKNOWN = "grams_unknown"  # confirmed with "Don't know yet"
    CONFIRMED = "confirmed"


@dataclass(frozen=True)
class Hold:
    """One thing that keeps filament from new plates.

    ``grams`` None: the whole spool, because the amount is unknown. ``counts`` False: still listed
    until the print is confirmed, but a later weighing already saw the loss.
    """

    held_as: HeldAs
    phase: HoldPhase
    label: str | None
    grams: Decimal | None
    estimate_g: Decimal | None = None
    print_id: UUID | None = None
    planned_run_id: UUID | None = None
    channel: int | None = None
    counts: bool = True
    is_certain: bool = True
    waste_missing: bool = False


@dataclass(frozen=True)
class FreeFilament:
    """Unrounded. Screens round what is free down, and what is reserved or short up.

    ``free_g`` is the figure for the owner; ``new_plates_g`` is what a plan may use and is the
    only one to compare a new plate with. They differ while a print holds the spool whole.
    """

    certainty: AmountCertainty
    net_g: Decimal | None  # the exact sum, also below 0
    is_upper_bound: bool  # "At most": for ``net_g`` and for the figures that follow from it
    estimated_since_g: Decimal  # slicer estimates that came off since the anchor

    reserved_g: Decimal  # reservations and linked estimates that count
    listed_g: Decimal  # the same, with those a later weighing already contains
    holds: tuple[Hold, ...]

    free_g: Decimal | None  # never below 0: what is missing is ``short_g``
    # Why ``free_g`` is None on a spool with a known amount. None on an unknown amount.
    free_unknown_until: FreeUnknownUntil | None
    new_plates_g: Decimal | None  # None only while the amount is unknown

    short_g: Decimal | None  # None while the amount is unknown
    short_is_at_least: bool
    # After the listed prints, without safety margin. Below 0: that much short.
    expected_left_g: Decimal | None

    amount_misses_waste: bool  # a slicer estimate that came off leaves out colour-change waste
    reserved_misses_waste: bool
    # A print since the last amount uses or used such an estimate (D2, criterion 74). A plate that
    # is only planned doesn't make it so; weighing the spool, or typing the grams, ends it.
    prints_miss_waste: bool = False
    # Of the reservations that count: what their plates should use, and the extra held on top.
    # Both None exactly when ``expected_left_g`` is.
    estimated_use_g: Decimal | None = None
    extra_held_g: Decimal | None = None
    # "At most" only because a weighing is kept and not counted: nobody was sure if a print that
    # still waits had started.
    uncounted_weighing_is_reason: bool = False
