"""The sentences of the history about a spool: its amounts, its details and its slot.

The words are those of docs/design/D9.md, "What is written down". They are stored for good, so a
change here only changes new entries. ``items`` holds what an entry shows in the history of one
spool, where the sentence starts with who and the spool is "it".

``history_reservation_text`` words what is reserved and ``history_print_text`` what a print used.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from filamentry.activity.contracts import Actor, LinkedItem, NamePart, Wording
from filamentry.activity.sentences import amount, moment
from filamentry.spools.administration import EntryKind, ReadingResult, TareCorrection
from filamentry.spools.contracts import SlotKind
from filamentry.spools.history_contracts import NotCountedReason
from filamentry.spools.history_format import (
    into_slot,
    joined,
    known_amount,
    left,
    out_of_slot,
    price,
    quoted,
    sentence_case,
    slot_name,
    slot_title,
    spool_item,
    weighing_time,
    when_earlier,
    who,
)
from filamentry.spools.models import Spool, WeighIn

# A weighing or rough amount that is only kept, and a change that a newer amount already contains.
_NOT_COUNTED = "Not counted: a newer amount counts."
_NO_CHANGE = "No change: a newer amount counts."


@dataclass(frozen=True)
class Words:
    sentence: Wording
    detail: Wording | None = None
    items: tuple[LinkedItem, ...] = ()
    # Of a settlement: whether it only moved grams, which can be taken back.
    can_be_undone: bool = False


# --- Adding, weighing and correcting --------------------------------------------------------------


def spool_added(actor: Actor, spool: Spool, reading: WeighIn | None) -> Words:
    colour = "" if spool.colour_name is None else f", {spool.colour_name.lower()}"

    if reading is None:
        how_much = left(None)
    elif reading.gross_g is None:
        how_much = f"About {left(reading.net_g)}"
    else:
        how_much = f"{amount(reading.gross_g)} on the scale, {left(reading.net_g)}"

    return Words(
        sentence=t"Added {spool_item(spool)}",
        detail=f"{spool.material}{colour}. {how_much}",
        items=(spool_item(spool, f"{who(actor)} added it"),),
    )


def spool_weighed(
    actor: Actor,
    spool: Spool,
    reading: WeighIn,
    result: ReadingResult,
    during: LinkedItem | None = None,
) -> Words:
    """A measurement, so no old and new amount."""
    assert reading.gross_g is not None  # noqa: S101 - only a scale reading is worded here
    on_the_scale = f"{amount(reading.gross_g)} on the scale"
    how_much = "" if result.reading_net_g is None else f", {left(result.reading_net_g)}"

    return Words(
        sentence=t"Weighed {spool_item(spool)}",
        detail=joined(
            [
                f"{on_the_scale}{how_much or '.'}",
                _why_not_counted(result, during),
                when_earlier("Weighed on", reading.measured_at),
            ]
        ),
        items=(spool_item(spool, f"{who(actor)} weighed it", on_the_scale),),
    )


def _why_not_counted(result: ReadingResult, during: LinkedItem | None) -> Wording | None:
    if result.is_latest:
        return None
    if result.not_counted is NotCountedReason.EMPTY_WEIGHT_UNKNOWN:
        return "Not counted: the empty weight isn't known."
    if result.not_counted is NotCountedReason.ORDER_UNKNOWN:
        # Its own link stands in the entry already, so this only needs the name.
        called = "the print" if during is None or during.name is None else during.name

        return f"Not counted: you weren't sure if {called} had started."

    return _NOT_COUNTED


def amount_estimated(
    actor: Actor,
    spool: Spool,
    reading: WeighIn,
    result: ReadingResult,
    during: LinkedItem | None = None,
) -> Words:
    assert result.reading_net_g is not None  # noqa: S101 - the owner typed it
    about = f"about {amount(result.reading_net_g)}"

    if result.is_latest:
        change = f"{sentence_case(known_amount(result.previous_net_g))} to {about}."
    else:
        change = f"{sentence_case(about)}."

    return Words(
        sentence=t"Entered a rough amount for {spool_item(spool)}",
        detail=joined(
            [change, _why_not_counted(result, during), when_earlier("On", reading.measured_at)]
        ),
        items=(spool_item(spool, f"{who(actor)} entered a rough amount"),),
    )


def amount_corrected(actor: Actor, spool: Spool, reading: WeighIn, result: ReadingResult) -> Words:
    """ "The number was wrong": the grams that are really on the spool."""
    assert reading.stated_net_g is not None  # noqa: S101 - the owner typed it
    change = f"{known_amount(result.previous_net_g)} to {amount(reading.stated_net_g)}."

    if not result.is_latest:
        change = _NO_CHANGE

    return Words(
        sentence=t"Corrected the amount of {spool_item(spool)}",
        detail=joined(
            [
                sentence_case(change),
                when_earlier("On", reading.measured_at),
                None if reading.note is None else quoted(reading.note),
            ]
        ),
        items=(spool_item(spool, f"{who(actor)} corrected the amount"),),
    )


@dataclass(frozen=True)
class AdjustedAmount:
    """``counts`` False: a newer weighing or amount already contains it."""

    kind: EntryKind
    grams: Decimal
    before_g: Decimal
    after_g: Decimal
    counts: bool
    note: str
    occurred_at: datetime


def amount_adjusted(actor: Actor, spool: Spool, adjusted: AdjustedAmount) -> Words:
    grams = amount(abs(adjusted.grams))
    change = f"{amount(adjusted.before_g)} to {amount(adjusted.after_g)}"

    if adjusted.kind is EntryKind.DISPOSAL:
        sentence = t"Threw away {grams} of {spool_item(spool)}"
        own = f"threw away {grams} of it"
        change = f"{change} left."
    else:
        sentence = t"Added {grams} to {spool_item(spool)}"
        own = f"added {grams} to it"
        change = f"{change} left."

    return Words(
        sentence=sentence,
        detail=joined(
            [
                change if adjusted.counts else _NO_CHANGE,
                when_earlier("On", adjusted.occurred_at),
                quoted(adjusted.note) if adjusted.note else None,
            ]
        ),
        items=(spool_item(spool, f"{who(actor)} {own}"),),
    )


def empty_weight_corrected(
    actor: Actor, spool: Spool, correction: TareCorrection, weighed_at: datetime | None
) -> Words:
    """``weighed_at``: when the weighing was saved, if only one is worked out again."""
    is_first = correction.previous_tare_g is None
    # A guess, copied from another spool, that turned out to be right.
    is_confirmed = correction.previous_tare_g == correction.tare_g
    verb = "Entered" if is_first else "Confirmed" if is_confirmed else "Corrected"
    was = known_amount(correction.previous_tare_g)
    amount_left = f"{known_amount(correction.previous_net_g)} to {known_amount(correction.net_g)}"
    amount_changed = correction.previous_net_g != correction.net_g
    corrects = None

    if weighed_at is not None:
        corrects = f"Corrects the weighing {weighing_time(weighed_at)}."
    elif correction.readings:
        corrects = f"Corrects {len(correction.readings):,} weighings."

    return Words(
        sentence=t"{verb} the empty spool weight of {spool_item(spool)}",
        detail=joined(
            [
                f"Empty spool {was}."
                if is_confirmed
                else f"Empty spool {was} to {amount(correction.tare_g)}.",
                f"Filament left {amount_left}." if amount_changed else None,
                None if is_confirmed else corrects,
            ]
        ),
        items=(
            spool_item(
                spool,
                f"{who(actor)} {verb.lower()} the empty weight",
                f"{amount_left} left" if amount_changed else None,
            ),
        ),
    )


# --- Describing, and taking out of use ------------------------------------------------------------

_FIELD_NAMES = {
    "label": "name",
    "colour_name": "colour",
    "colour_hex": "colour",
    "price": "price",
    "bought_net_g": "full weight",
    "notes": "note",
}


@dataclass(frozen=True)
class ChangedDetail:
    old: str
    new: str
    # The old value at the start of a sentence. The owner's own text keeps its small letter: eSUN.
    old_first: str


def spool_described(
    actor: Actor, spool: Spool, before: Mapping[str, object], after: Mapping[str, object]
) -> Words:
    """``before`` and ``after`` hold the fields that changed."""
    details = _changed_details(before, after)

    if len(details) > 1:
        return Words(
            sentence=t"Changed {len(details)} details of {spool_item(spool)}",
            detail=" ".join(
                f"{sentence_case(name)} {detail.old} to {detail.new}."
                for name, detail in details.items()
            ),
            items=(spool_item(spool, f"{who(actor)} changed {len(details)} details"),),
        )

    [(name, detail)] = details.items()

    if name == "name":
        return Words(
            sentence=t"Renamed {NamePart(detail.old)} to {spool_item(spool)}",
            items=(spool_item(spool, t"{who(actor)} renamed it from {NamePart(detail.old)}"),),
        )

    if name == "note" and before["notes"] is None:
        return Words(
            sentence=t"Added a note to {spool_item(spool)}",
            detail=detail.new,
            items=(spool_item(spool, f"{who(actor)} added a note"),),
        )

    if name == "note" and after["notes"] is None:
        return Words(
            sentence=t"Removed the note of {spool_item(spool)}",
            detail=detail.old,
            items=(spool_item(spool, f"{who(actor)} removed the note"),),
        )

    return Words(
        sentence=t"Changed the {name} of {spool_item(spool)}",
        detail=f"{detail.old_first} to {detail.new}.",
        items=(spool_item(spool, f"{who(actor)} changed the {name}"),),
    )


def _changed_details(
    before: Mapping[str, object], after: Mapping[str, object]
) -> dict[str, ChangedDetail]:
    """Old and new per detail. A colour is one detail: its code only counts under the same name."""
    fields = [field for field in before if field != "colour_hex" or "colour_name" not in before]

    return {
        _FIELD_NAMES.get(field, field): _changed_detail(field, before[field], after[field])
        for field in fields
    }


def _changed_detail(field: str, before: object, after: object) -> ChangedDetail:
    old = _field_text(field, before)

    return ChangedDetail(
        old=old,
        new=_field_text(field, after),
        old_first=sentence_case(old) if before is None else old,
    )


def _field_text(field: str, value: object) -> str:
    if value is None:
        return "none" if field == "notes" else "unknown"
    if field == "notes":
        return quoted(str(value))
    if isinstance(value, Decimal):
        return price(value) if field == "price" else amount(value)

    return str(value)


def spool_used_up(actor: Actor, spool: Spool, net_g: Decimal | None, slot: str | None) -> Words:
    """``slot``: where it was, "out of slot 2". It leaves the printer in the same step."""
    return Words(
        sentence=t"Marked {spool_item(spool)} as used up",
        detail=joined([left(net_g), None if slot is None else f"Taken {slot}."]),
        items=(spool_item(spool, f"{who(actor)} marked it as used up"),),
    )


def spools_used_up(
    actor: Actor, spools: Sequence[Spool], left_g: Mapping[UUID, Decimal | None]
) -> Words:
    """Several in one act, so one entry."""
    return Words(
        sentence=t"Marked {len(spools)} spools as used up",
        detail=t"{[spool_item(spool) for spool in spools]}.",
        items=tuple(
            spool_item(spool, f"{who(actor)} marked it as used up", left(left_g[spool.id]))
            for spool in spools
        ),
    )


def spool_deleted(actor: Actor, spool: Spool, net_g: Decimal | None) -> Words:
    return Words(
        sentence=t"Deleted {spool_item(spool)}",
        detail=left(net_g),
        items=(spool_item(spool, f"{who(actor)} deleted it"),),
    )


def spool_in_use_again(actor: Actor, spool: Spool, net_g: Decimal | None, old_label: str) -> Words:
    renamed = None if spool.label == old_label else t"Renamed from {NamePart(old_label)}."

    return Words(
        sentence=t"Took {spool_item(spool)} into use again",
        detail=joined([left(net_g), renamed]),
        items=(spool_item(spool, f"{who(actor)} took it into use again"),),
    )


# --- Slots ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SlotContent:
    """What a slot held. ``known`` False: nobody had said; else without a spool it was empty."""

    known: bool
    spool: Spool | None = None
    since: datetime | None = None

    @property
    def called(self) -> LinkedItem | str:
        if self.spool is not None:
            return spool_item(self.spool)

        return "empty" if self.known else "unknown"


@dataclass(frozen=True)
class SlotMove:
    """One slot, from one content to another. ``left_slots``: where the new spool came from."""

    kind: SlotKind
    channel: int | None
    before: SlotContent
    after: SlotContent
    since: datetime
    left_slots: Sequence[tuple[SlotKind, int | None]] = ()


def slot_changed(actor: Actor, move: SlotMove) -> Words:
    title = slot_title(move.kind, move.channel)
    since = when_earlier("Since", move.since)
    before, after = move.before.spool, move.after.spool

    if after is not None:
        put = into_slot(move.kind, move.channel)
        came_from = [
            t"{slot_title(kind, channel)}: {spool_item(after)} to unknown."
            for kind, channel in move.left_slots
        ]
        # Several spools can be in an unknown slot, so nothing made room there.
        swapped = (
            None
            if move.kind is SlotKind.UNKNOWN
            else t"{title}: {move.before.called} to {spool_item(after)}."
        )

        return Words(
            sentence=t"Put {spool_item(after)} {put}",
            detail=joined([swapped, *came_from, since]),
            items=(spool_item(after, f"{who(actor)} put it {put}"), *_taken_out(actor, move)),
        )

    if before is not None and (move.after.known or move.kind is SlotKind.UNKNOWN):
        return Words(
            sentence=t"Took {spool_item(before)} {out_of_slot(move.kind, move.channel)}",
            detail=joined(
                [
                    t"{title}: {spool_item(before)} to empty." if move.after.known else None,
                    since,
                ]
            ),
            items=_taken_out(actor, move),
        )

    return Words(
        sentence=t"Set {slot_name(move.kind, move.channel)} to {move.after.called}",
        detail=joined([t"{title}: {move.before.called} to {move.after.called}.", since]),
        items=_taken_out(actor, move),
    )


def _taken_out(actor: Actor, move: SlotMove) -> tuple[LinkedItem, ...]:
    """The history of the spool that was in the slot."""
    if move.before.spool is None:
        return ()

    slot = slot_name(move.kind, move.channel)

    if move.after.known or move.kind is SlotKind.UNKNOWN:
        own = f"{who(actor)} took it {out_of_slot(move.kind, move.channel)}"
    else:
        own = f"{who(actor)} set {slot} to unknown"

    return (spool_item(move.before.spool, own),)


def slot_start_changed(
    actor: Actor, move: SlotMove, moved_print: LinkedItem | None = None
) -> Words:
    """The same content, but since an earlier moment than was recorded.

    ``moved_print``: the print that moves to another spool because of it.
    """
    assert move.before.since is not None  # noqa: S101 - what is in the slot now is recorded
    spool = move.after.spool
    slot = into_slot(move.kind, move.channel)
    times = f"{moment(move.before.since)} to {moment(move.since)}."
    prints = () if moved_print is None else (moved_print,)

    if spool is None:
        return Words(
            sentence=t"Changed since when {slot_name(move.kind, move.channel)} is empty",
            detail=times,
            items=prints,
        )

    own = spool_item(spool, f"{who(actor)} changed since when it is {slot}")

    return Words(
        sentence=t"Changed since when {spool_item(spool)} is {slot}",
        detail=times,
        items=(own, *prints),
    )
