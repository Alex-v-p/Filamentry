"""Contract types for the history of one spool (H40) and for undoing.

Part of the module's contract like ``contracts.py``. The history gives facts per line; the page
words them.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from filamentry.spools.print_contracts import SpoolChange


class HistoryKind(StrEnum):
    """Every kind of line of H40."""

    FIRST_AMOUNT = "first_amount"  # the first weighing or typed amount
    WEIGHED = "weighed"
    ROUGH_AMOUNT = "rough_amount"
    NUMBER_WAS_WRONG = "number_was_wrong"
    WEIGHED_NOT_COUNTED = "weighed_not_counted"
    EMPTY_WEIGHT_CHANGED = "empty_weight_changed"
    THREW_AWAY = "threw_away"
    ADDED = "added"
    UNDONE = "undone"  # takes back something thrown away or added, or puts it back
    PRINT = "print"
    PRINT_OPEN = "print_open"  # runs, or waits for its grams
    PRINT_CORRECTED = "print_corrected"
    PRINT_MOVED = "print_moved"  # moved to or from another spool
    PRINT_REMOVED = "print_removed"
    PRINT_PUT_BACK = "print_put_back"
    PRINT_TAKEN_BACK = "print_taken_back"  # by a merge or an undo
    ALREADY_RECORDED = "already_recorded"  # the same confirmation came again


class NotCountedReason(StrEnum):
    ORDER_UNKNOWN = "order_unknown"  # the owner wasn't sure if the print had started
    EMPTY_WEIGHT_UNKNOWN = "empty_weight_unknown"
    BELOW_EMPTY_WEIGHT = "below_empty_weight"
    UNDONE = "undone"


@dataclass(frozen=True)
class HistoryLine:
    """One line, with the amount left right after it.

    ``change_g`` None: unknown, or there is no change to name. 0 is "No change". ``happened_at`` is
    the time to show, always the real one for what the owner did.
    """

    id: UUID
    kind: HistoryKind
    happened_at: datetime | None
    change_g: Decimal | None
    left_g: Decimal | None
    left_is_at_most: bool = False
    # Of a print that a later amount already contains: what it used.
    used_g: Decimal | None = None
    already_weighed: bool = False
    # A weighing, with the empty weight that counts now.
    gross_g: Decimal | None = None
    tare_g: Decimal | None = None
    tare_is_guess: bool = False
    # The empty weight before it changed.
    previous_tare_g: Decimal | None = None
    # What a weighing said before the empty weight was corrected.
    previous_net_g: Decimal | None = None
    # Grams the owner typed instead of weighing: a rough amount, or "The number was wrong".
    stated_g: Decimal | None = None
    corrects_amount: bool = False
    not_counted: NotCountedReason | None = None
    during_attempt_id: UUID | None = None
    # A print.
    attempt_id: UUID | None = None
    print_label: str | None = None
    is_estimate: bool = False
    waste_missing: bool = False
    other_spool_id: UUID | None = None  # where it moved to or came from
    note: str | None = None


# --- Undo -----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class UndoOutcome:
    """The effect of an undo, for the question before it and the message after it.

    ``event_id`` is the entry of the undo, None in a preview. ``amounts`` has every spool whose
    amount the entry changed; equal amounts are "No change", because of a newer weighing.
    ``back_in_slot``: per spool that marking it as used up took out of its slot, whether it is back;
    another spool may stand there by now. After undoing a slot change it only has a spool that
    stays out of the slot because it is used up. ``slots_back_since``: the earliest start of what
    an undone slot change brought back, None when it brought nothing back.
    """

    event_id: UUID | None
    amounts: tuple[SpoolChange, ...] = ()
    back_in_slot: tuple[tuple[UUID, bool], ...] = ()
    slots_back_since: datetime | None = None
