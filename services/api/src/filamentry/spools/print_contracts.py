"""Contract types about prints: what ``printer`` tells this module, and what it can ask back.

Part of the module's contract like ``contracts.py``: other modules may import both. This module may
not ask ``printer`` anything, so it only knows a print from what it was told here.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID

from filamentry.spools.contracts import AttemptTimes, SlotKind, SpoolToSpool

# --- What a print is -----------------------------------------------------------------------------


@dataclass(frozen=True, order=True)
class KnownContent:
    """One change of a slot that the owner had entered: from ``since`` on, this spool was in it.
    ``spool_id`` None: from then on nobody knows what was in it.

    The same spool that is put in again later is another change. ``until`` is when it had left
    again, as far as was said then; None: not yet. When the slot turns out to have had it longer,
    that is news too.
    """

    slot_kind: SlotKind
    channel: int | None
    spool_id: UUID | None
    since: datetime
    until: datetime | None = None


@dataclass(frozen=True)
class PrintUse:
    """One filament that a print uses, and where it comes from.

    ``slot_kind`` None: nobody knows which slot. The material and colour are those of the linked
    model or plate, never what the printer reported; None fits every spool. ``estimate_g`` is only
    given when the estimate is current, confirmed, and of this filament.

    ``known_when_named`` is for a print logged by hand, about which no printer said anything. The
    owner then answers for every change of a slot that was entered when it was logged, listed here,
    and for a slot that was unknown at the start. Only a change that is entered afterwards brings
    another spool. The spool that the owner named is always told as ``chosen_spool_id``, also when
    it was in a slot: slots change, and which one it was in is looked up at every read. None: the
    slots say which spools it used, or ``chosen_spool_id`` alone does.
    """

    material: str | None = None
    colour_name: str | None = None
    colour_hex: str | None = None
    slot_kind: SlotKind | None = None
    channel: int | None = None
    estimate_g: Decimal | None = None
    waste_missing: bool = False  # the estimate probably leaves out colour-change waste
    chosen_spool_id: UUID | None = None  # the owner said which spool it was
    known_when_named: tuple[KnownContent, ...] | None = None
    covered_by_other: tuple[UUID, ...] = ()
    # A printer with just a holder can suggest it in the form even on a hand
    # log. Its slot history alone is not the owner's choice.
    unassigned_manual: bool = False


@dataclass(frozen=True)
class PrintReport:
    """Everything this module has to know about one print, whole every time.

    ``has_ended``: reported by the printer, or entered by the owner. An ``ended_by`` alone, of a
    printer that was seen idle or printing something else, counts as an end too. Leave both out
    while the state is unknown or the status is lost: the print then counts as running.

    ``uses`` empty: nothing is known, so every spool of its kind may be the one. ``removed``: the
    print is gone (removed, or merged into another one) and holds nothing. Its confirmed usage is
    taken back with ``void_usage``.

    ``merged_ids``: every record that was merged into this one, also through another record that was
    merged itself. What the owner answered about one of them, when weighing a spool, is about this
    print. After an undo of the merge the record is no longer in it. ``later_part_ids``: those of
    them that are only a later part of the print, because the printer started it again. "Before it
    started" about one says nothing about the start of the whole print.

    Send the first report before ``link_run``: only then is it known whether the print is a demo
    print. Refused: a chosen spool, or a plate, of the other kind.
    """

    attempt_id: UUID
    # The slots that it follows: ``OWN_SLOTS``, or those of the recorded demo. Left out for a print
    # of the owner: the own slots.
    printer_id: UUID | None
    label: str | None
    simulated: bool
    planned_run_id: UUID | None
    times: AttemptTimes
    has_ended: bool
    running_seen_at: datetime | None = None
    result: str | None = None  # as reported or entered; None: unknown
    uses: tuple[PrintUse, ...] = ()
    removed: bool = False
    # "Is it the same print?" waits for an answer, so a weighing never offers to confirm it.
    same_print_open: bool = False
    merged_ids: tuple[UUID, ...] = ()
    later_part_ids: tuple[UUID, ...] = ()


@dataclass(frozen=True)
class PrintSpool:
    """One spool of a print, for the lines of the result form.

    A slot whose content changed during the print gives one of these per spool. ``spool_id`` None:
    for a part of the print nobody knows what was in the slot.
    """

    spool_id: UUID | None
    slot_kind: SlotKind | None
    channel: int | None
    in_slot_from: datetime | None  # None: since the start of the print, or longer
    in_slot_until: datetime | None  # None: until its end, or still
    # Only for one spool during the whole print, and for the filament that is on it.
    estimate_g: Decimal | None = None
    waste_missing: bool = False
    from_uncertain_swap: bool = False


# --- What a weighing says about a print ----------------------------------------------------------


@dataclass(frozen=True)
class Measured:
    """The first weighing after the print tells what the print used."""

    used_g: Decimal


@dataclass(frozen=True)
class MeasuredUse:
    """One safe application of a scale difference, rechecked when it is accepted."""

    weigh_in_id: UUID
    attempt_id: UUID
    spool_id: UUID
    used_g: Decimal
    basis: str
    line_id: UUID | None
    channel: int | None


class NotMeasuredReason(StrEnum):
    NOT_WEIGHED = "not_weighed"  # no counted weighing after the end of the print
    # The amount before the weighing wasn't reliable.
    UNKNOWN = "unknown"
    AT_MOST = "at_most"
    ROUGH = "rough"
    ESTIMATED = "estimated"
    OTHER_PRINT = "other_print"  # another unconfirmed print used the spool too
    NOT_LIGHTER = "not_lighter"


@dataclass(frozen=True)
class NotMeasured:
    reason: NotMeasuredReason


# --- Taking back, moving and unlinking -----------------------------------------------------------


class VoidReason(StrEnum):
    """Why the usage of a print is taken back; the history of the spool says it."""

    REMOVED = "removed"
    MERGED = "merged"
    UNDONE = "undone"  # an undo, or a change of the times that is settled again


@dataclass(frozen=True)
class SpoolChange:
    """What is on a spool before and after. None: unknown."""

    spool_id: UUID
    net_g_before: Decimal | None
    net_g_after: Decimal | None


@dataclass(frozen=True)
class VoidedUsage:
    """``changed`` False: nothing was confirmed, or it was taken back already.

    ``went_back`` holds the spools that got grams back; one that was weighed since is not in it.
    """

    changed: bool
    number: int
    went_back: tuple[SpoolChange, ...] = ()


@dataclass(frozen=True)
class UsageMove:
    """Usage that was charged to the wrong spool (H33.7). ``settlement_number`` is the one read.

    ``channel``: only the line of this slot, because the print can have used the spool from another
    one too. None: every line of that spool.

    ``named_in``: for a print logged by hand, the slot that the spool of a line without one was in
    when the owner named it (``moves_that_apply``). Only that line moves, and it gets this slot, so
    that a later swap of another slot doesn't move its grams again (D4, criterion 64).
    """

    attempt_id: UUID
    settlement_number: int
    from_spool_id: UUID
    to_spool_id: UUID
    channel: int | None = None
    named_in: int | Literal[SlotKind.EXTERNAL] | None = None

    @property
    def between(self) -> SpoolToSpool:
        return SpoolToSpool(self.from_spool_id, self.to_spool_id, self.channel, self.named_in)


class ReturnReservation(StrEnum):
    """What a plate gets back when a print turns out not to be it."""

    ALWAYS = "always"  # a merge, an undo: as before, also when the spool falls short
    # A confirmed print that is unlinked or removed: all of the plate, or nothing.
    IF_IT_FITS = "if_it_fits"
