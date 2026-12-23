"""Every sentence that the history has about filament.

The words are those of docs/design/D9.md, "What is written down". They are stored for good, so a
change here only changes new entries. ``items`` holds what an entry shows in the history of one
spool, where the sentence starts with who and the spool is "it".
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from string.templatelib import Template
from uuid import UUID

from filamentry.activity.contracts import Actor, LinkedItem, NamePart, Wording
from filamentry.activity.sentences import moment, old_to_new
from filamentry.spools.administration import EntryKind, ReadingResult, TareCorrection
from filamentry.spools.contracts import PrintChanges, SlotKind
from filamentry.spools.history_format import (
    amount,
    balances,
    in_code_order,
    into_slot,
    joined,
    known_amount,
    left,
    number_word,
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


def spool_weighed(actor: Actor, spool: Spool, reading: WeighIn, result: ReadingResult) -> Words:
    """A measurement, so no old and new amount."""
    assert reading.gross_g is not None  # noqa: S101 - only a scale reading is worded here
    on_the_scale = f"{amount(reading.gross_g)} on the scale"

    return Words(
        sentence=t"Weighed {spool_item(spool)}",
        detail=joined(
            [
                f"{on_the_scale}, {left(result.reading_net_g)}",
                None if result.is_latest else _NOT_COUNTED,
                when_earlier("Weighed on", reading.measured_at),
            ]
        ),
        items=(spool_item(spool, f"{who(actor)} weighed it", on_the_scale),),
    )


def amount_estimated(actor: Actor, spool: Spool, reading: WeighIn, result: ReadingResult) -> Words:
    about = f"about {amount(result.reading_net_g)}"

    if result.is_latest:
        change = f"{sentence_case(known_amount(result.previous_net_g))} to {about}."
    else:
        change = f"{sentence_case(about)}. {_NOT_COUNTED}"

    return Words(
        sentence=t"Entered a rough amount for {spool_item(spool)}",
        detail=joined([change, when_earlier("On", reading.measured_at)]),
        items=(spool_item(spool, f"{who(actor)} entered a rough amount"),),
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
    elif adjusted.kind is EntryKind.RECEIPT:
        sentence = t"Added {grams} to {spool_item(spool)}"
        own = f"added {grams} to it"
        change = f"{change} left."
    else:
        sentence = t"Corrected the amount of {spool_item(spool)}"
        own = "corrected the amount"
        change = f"{change}."

    return Words(
        sentence=sentence,
        detail=joined(
            [
                change if adjusted.counts else _NO_CHANGE,
                when_earlier("On", adjusted.occurred_at),
                quoted(adjusted.note),
            ]
        ),
        items=(spool_item(spool, f"{who(actor)} {own}"),),
    )


def empty_weight_corrected(
    actor: Actor, spool: Spool, correction: TareCorrection, weighed_at: datetime | None
) -> Words:
    """``weighed_at``: when the weighing was saved, if only one is worked out again."""
    is_first = correction.previous_tare_g is None
    verb = "Entered" if is_first else "Corrected"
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
                f"Empty spool {was} to {amount(correction.tare_g)}.",
                f"Filament left {amount_left}." if amount_changed else None,
                corrects,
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


def spool_in_use_again(actor: Actor, spool: Spool, net_g: Decimal | None) -> Words:
    return Words(
        sentence=t"Took {spool_item(spool)} into use again",
        detail=left(net_g),
        items=(spool_item(spool, f"{who(actor)} took it into use again"),),
    )


# --- Settings -------------------------------------------------------------------------------------

LOW_STOCK_SETTING = "Low stock limit"


def low_stock_changed(before_g: Decimal | None, after_g: Decimal | None) -> Words:
    before = "Off" if before_g is None else amount(before_g)
    after = "off" if after_g is None else amount(after_g)

    return Words(sentence=t'Changed "{LOW_STOCK_SETTING}"', detail=t"{old_to_new(before, after)}.")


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


def slot_start_changed(actor: Actor, move: SlotMove) -> Words:
    """The same content, but since an earlier moment than was recorded."""
    assert move.before.since is not None  # noqa: S101 - what is in the slot now is recorded
    spool = move.after.spool
    slot = into_slot(move.kind, move.channel)
    times = f"{moment(move.before.since)} to {moment(move.since)}."

    if spool is None:
        return Words(
            sentence=t"Changed since when {slot_name(move.kind, move.channel)} is empty",
            detail=times,
        )

    return Words(
        sentence=t"Changed since when {spool_item(spool)} is {slot}",
        detail=times,
        items=(spool_item(spool, f"{who(actor)} changed since when it is {slot}"),),
    )


# --- Reservations ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class HeldFilament:
    """What one planned print holds of one spool."""

    planned_run_id: UUID
    label: str
    spool: Spool
    channel: int | None
    grams: Decimal

    @property
    def run(self) -> LinkedItem:
        return LinkedItem("planned_run", self.planned_run_id, self.label)


def reservations_changed(
    actor: Actor,
    before: Sequence[HeldFilament],
    after: Sequence[HeldFilament],
    models: Sequence[LinkedItem],
) -> Words:
    """``before`` and ``after`` are everything these planned prints hold, also what stays."""
    planned = _planned_prints(after or before, models)
    freed = _per_spool(before)
    held = _per_spool(after)
    amounts = _amounts(after or before)
    items = (*_own_reservations(actor, before, after, models), *_runs([*before, *after]))

    if not after:
        verb = "is" if len(freed) == 1 else "are"

        return Words(
            sentence=t"Ended the reservation for {planned}",
            detail=t"{amounts} {verb} free again.",
            items=items,
        )

    total_g = sum(held.values(), Decimal(0))

    if not before:
        return Words(
            sentence=t"Reserved {amount(total_g)} for {planned}",
            detail=t"{amounts}.",
            items=items,
        )

    total_before_g = sum(freed.values(), Decimal(0))
    change = "" if total_before_g == total_g else f"{amount(total_before_g)} to "

    return Words(
        sentence=t"Changed the reservation for {planned}",
        detail=t"Reserved {change}{amount(total_g)}: {amounts}.",
        items=items,
    )


def _own_reservations(
    actor: Actor,
    before: Sequence[HeldFilament],
    after: Sequence[HeldFilament],
    models: Sequence[LinkedItem],
) -> list[LinkedItem]:
    """What a spool shows: "You reserved 565 g", "For six plates of NAS enclosure"."""
    items = []

    for spool in _spools([*before, *after]):
        old = [held for held in before if held.spool.id == spool.id]
        new = [held for held in after if held.spool.id == spool.id]
        old_g = sum((held.grams for held in old), Decimal(0))
        new_g = sum((held.grams for held in new), Decimal(0))

        if set(old) == set(new):
            items.append(spool_item(spool))
            continue

        if not new:
            own = f"released {amount(old_g)}"
        elif old and old_g != new_g:
            own = f"changed what is reserved from {amount(old_g)} to {amount(new_g)}"
        else:
            own = f"reserved {amount(new_g)}"

        planned = _planned_prints(new or old, models)
        items.append(spool_item(spool, f"{who(actor)} {own}", t"For {planned}"))

    return items


def _planned_prints(held: Sequence[HeldFilament], models: Sequence[LinkedItem]) -> Wording:
    """ "six plates of NAS enclosure", or the one plate by its name."""
    runs = _runs(held)

    if len(runs) == 1 and not models:
        return t"{runs[0]}"

    plates = f"{number_word(len(runs))} plate{'' if len(runs) == 1 else 's'}"

    return t"{plates} of {list(models)}" if models else plates


def filament_kept(actor: Actor, held: Sequence[HeldFilament]) -> Words:
    """The planned print ended, and nobody has said yet what it used."""
    run = held[0].run

    return Words(
        sentence=t"Kept the reservation for {run}",
        detail=t"{_amounts(held)}. It ended, and what it used isn't confirmed yet.",
        items=_run_event_items(actor, held, "kept {} reserved"),
    )


def reservation_closed(
    actor: Actor, ended: Sequence[HeldFilament], kept: Sequence[HeldFilament], attempt_id: UUID
) -> Words:
    """A confirmed print turned out to be this planned one. ``kept``: its use is still unknown."""
    print_item = LinkedItem("attempt", attempt_id, None)
    run = (ended or kept)[0].run
    still_reserved = _reserved_while_unknown(kept)
    items = (
        *_run_event_items(actor, ended, "ended the reservation of {}"),
        *_run_event_items(actor, _not_in(kept, ended), "kept {} reserved"),
        print_item,
    )

    if not ended:
        return Words(sentence=t"Kept the reservation for {run}", detail=still_reserved, items=items)

    return Words(
        sentence=t"Ended the reservation for {run}",
        detail=joined([t"{_amounts(ended)}. The print is confirmed.", still_reserved]),
        items=items,
    )


def _reserved_while_unknown(held: Sequence[HeldFilament], *, again: bool = False) -> Wording | None:
    """``again``: it had ended, until a correction made the grams unknown."""
    if not held:
        return None

    is_one = len(_spools(held)) == 1

    if again:
        state = "is reserved again" if is_one else "are reserved again"
    else:
        state = "stays reserved" if is_one else "stay reserved"

    return t"{_amounts(held)} {state}, because what it used is unknown."


def reservation_restored(actor: Actor, held: Sequence[HeldFilament], attempt_id: UUID) -> Words:
    run = held[0].run

    return Words(
        sentence=t"Reserved filament for {run} again",
        detail=t"{_amounts(held)}. The print was unlinked from it.",
        items=(
            *_run_event_items(actor, held, "reserved {} again"),
            LinkedItem("attempt", attempt_id, None),
        ),
    )


def _run_event_items(
    actor: Actor, held: Sequence[HeldFilament], own: str
) -> tuple[LinkedItem, ...]:
    """``own`` has {} where the grams of the spool go."""
    grams = _per_spool(held)

    return tuple(
        spool_item(
            spool, f"{who(actor)} {own.format(amount(grams[spool.id]))}", t"For {held[0].run}"
        )
        for spool in _spools(held)
    )


def _not_in(held: Sequence[HeldFilament], others: Sequence[HeldFilament]) -> list[HeldFilament]:
    """A spool has one text of its own per entry, also when only one of its colours ended."""
    spool_ids = {other.spool.id for other in others}

    return [one for one in held if one.spool.id not in spool_ids]


def _spools(held: Sequence[HeldFilament]) -> list[Spool]:
    return in_code_order({one.spool.id: one.spool for one in held})


def _runs(held: Sequence[HeldFilament]) -> list[LinkedItem]:
    return list({one.planned_run_id: one.run for one in held}.values())


def _per_spool(held: Sequence[HeldFilament]) -> dict[UUID, Decimal]:
    totals: dict[UUID, Decimal] = {}

    for one in held:
        totals[one.spool.id] = totals.get(one.spool.id, Decimal(0)) + one.grams

    return totals


def _amounts(held: Sequence[HeldFilament]) -> list[Template]:
    """ "174 g Black A B-04 and 565 g White W-02"."""
    totals = _per_spool(held)

    return [t"{amount(totals[spool.id])} {spool_item(spool)}" for spool in _spools(held)]


# --- What a print used ----------------------------------------------------------------------------


@dataclass(frozen=True)
class UsedFilament:
    spool: Spool | None
    grams: Decimal | None


@dataclass(frozen=True)
class SettledPrint:
    """A confirmation or a correction. ``used_before`` None: nothing was confirmed yet."""

    attempt_id: UUID
    label: str | None
    simulated: bool
    also: PrintChanges
    used_before: Sequence[UsedFilament] | None
    used_after: Sequence[UsedFilament]
    # Per spool the settlement touched, what was left on it.
    left_before: Mapping[UUID, Decimal | None]
    left_after: Mapping[UUID, Decimal | None]
    # Reservations that ended on spools the print did not use after all.
    released: Sequence[HeldFilament]
    # Reservations that stay, or came back, because it is unknown what the print used.
    kept: Sequence[HeldFilament]
    reopened: Sequence[HeldFilament]

    @property
    def called(self) -> Wording | LinkedItem:
        if self.also.called is not None:
            return self.also.called

        return LinkedItem("attempt", self.attempt_id, self.label) if self.label else "a print"


def print_settled(actor: Actor, settled: SettledPrint) -> Words:
    simulated = "A simulated print, so no spool changed." if settled.simulated else None
    reserved = [
        _reserved_while_unknown(settled.kept),
        _reserved_while_unknown(settled.reopened, again=True),
    ]

    if settled.used_before is None:
        return Words(
            sentence=t"Saved the result of {settled.called}",
            detail=joined(
                [settled.also.result, t"{_used(settled.used_after)} used.", *reserved, simulated]
            ),
            items=_print_items(actor, settled, t"saved the result of {settled.called}"),
        )

    corrected = _the_print(settled)
    moved = _moved_filament(settled)

    if moved is not None:
        return Words(
            sentence=(
                t"Moved {amount(moved.grams)} of {settled.called}"
                t" from {spool_item(moved.source)} to {spool_item(moved.target)}"
            ),
            detail=joined(
                [*(_left_change(settled) or ["What is left stays the same."]), simulated]
            ),
            items=_print_items(actor, settled, t"corrected {corrected}"),
            can_be_undone=True,
        )

    return Words(
        sentence=t"Corrected {corrected}",
        detail=joined(
            [
                settled.also.result,
                *_usage_change(settled, settled.used_before),
                *reserved,
                simulated,
            ]
        ),
        items=_print_items(actor, settled, t"corrected {corrected}"),
    )


@dataclass(frozen=True)
class MovedFilament:
    grams: Decimal
    source: Spool
    target: Spool


def _moved_filament(settled: SettledPrint) -> MovedFilament | None:
    """The same grams, but some of them from one other spool: a swap that was told later.

    None when the caller changed more: the entry is undone as a whole, and spools can only take
    back the grams.
    """
    if settled.also.result is not None or settled.also.changes:
        return None

    lines = [*(settled.used_before or ()), *settled.used_after]

    if not settled.used_before or any(line.spool is None or line.grams is None for line in lines):
        return None

    spools = {line.spool.id: line.spool for line in lines if line.spool is not None}
    before = _per_used_spool(settled.used_before)
    after = _per_used_spool(settled.used_after)
    more = {
        spool_id: (after.get(spool_id) or Decimal(0)) - (before.get(spool_id) or Decimal(0))
        for spool_id in spools
    }
    differing = sorted((grams, spool_id) for spool_id, grams in more.items() if grams != 0)

    if len(differing) != 2 or differing[0][0] + differing[1][0] != 0:
        return None

    [(_, source_id), (grams, target_id)] = differing

    return MovedFilament(grams, spools[source_id], spools[target_id])


def _the_print(settled: SettledPrint) -> Wording:
    if settled.also.called is not None:
        return t"the print of {settled.called}"

    return t"the print {settled.called}" if settled.label else "a print"


def _usage_change(settled: SettledPrint, before: Sequence[UsedFilament]) -> list[Wording]:
    """Old to new. Where a line came from can change too, or its place around a weighing."""
    old = _per_used_spool(before)
    new = _per_used_spool(settled.used_after)

    if old == new:
        if settled.left_before == settled.left_after:
            return ["The grams stay the same."]

        return ["The grams stay the same.", *_left_change(settled)]

    if len(old) == 1 and old.keys() == new.keys():
        [spool_id] = old
        change = f"{known_amount(old[spool_id])} to {known_amount(new[spool_id])}."

        return [sentence_case(change)]

    return [t"{_used(before)} to {_used(settled.used_after, starts=False)}."]


def _left_change(settled: SettledPrint) -> list[Wording]:
    """What is left on each spool that got another amount."""
    changed = {
        line.spool.id: line.spool
        for line in [*(settled.used_before or ()), *settled.used_after]
        if line.spool is not None
        and settled.left_before[line.spool.id] != settled.left_after[line.spool.id]
    }

    return [*balances(changed, settled.left_before, settled.left_after)]


def _per_used_spool(used: Sequence[UsedFilament]) -> dict[UUID | None, Decimal | None]:
    """The colours of one spool together; unknown when one of them is."""
    totals: dict[UUID | None, Decimal | None] = {}

    for line in used:
        spool_id = None if line.spool is None else line.spool.id
        known = totals.get(spool_id, Decimal(0))
        totals[spool_id] = None if known is None or line.grams is None else known + line.grams

    return totals


def _used(used: Sequence[UsedFilament], *, starts: bool = True) -> list[Template]:
    """ "135.23 g of Black B B-01 and 9 g of an unknown spool". ``starts``: begins a sentence."""
    totals = _per_used_spool(used)
    spools = {line.spool.id: line.spool for line in used if line.spool is not None}
    order = [spool.id for spool in in_code_order(spools)]
    pieces: list[Template] = []

    for spool_id in [*order, None]:
        if spool_id not in totals:
            continue

        grams = totals[spool_id]
        how_much = "an unknown amount" if grams is None else amount(grams)
        source = "an unknown spool" if spool_id is None else spool_item(spools[spool_id])
        first = starts and not pieces
        pieces.append(t"{sentence_case(how_much) if first else how_much} of {source}")

    return pieces


def _print_items(actor: Actor, settled: SettledPrint, own: Wording) -> tuple[LinkedItem, ...]:
    """The print, and every spool it used, used before the correction, or no longer reserves."""
    lines = [*(settled.used_before or ()), *settled.used_after]
    used = {line.spool.id: line.spool for line in lines if line.spool is not None}
    released = [held for held in settled.released if held.spool.id not in used]
    kept = [held for held in _not_in(settled.kept, released) if held.spool.id not in used]
    reopened = [
        held for held in _not_in(settled.reopened, [*released, *kept]) if held.spool.id not in used
    ]
    own_sentence = t"{who(actor)} {own}"

    return (
        LinkedItem("attempt", settled.attempt_id, settled.label),
        *(
            spool_item(spool, own_sentence, _own_usage(settled, spool.id))
            for spool in in_code_order(used)
        ),
        *_unused_items(own_sentence, released, "Not used. Its {} is free again"),
        *_unused_items(own_sentence, kept, "Its {} stays reserved"),
        *_unused_items(own_sentence, reopened, "Its {} is reserved again"),
        *settled.also.items,
    )


def _unused_items(sentence: Wording, held: Sequence[HeldFilament], detail: str) -> list[LinkedItem]:
    """Spools that were only reserved. ``detail`` has {} where the grams of the spool go."""
    grams = _per_spool(held)

    return [
        spool_item(spool, sentence, detail.format(amount(grams[spool.id])))
        for spool in _spools(held)
    ]


def _own_usage(settled: SettledPrint, spool_id: UUID) -> str:
    after = _own_amount(settled.used_after, spool_id)

    if settled.used_before is None:
        return sentence_case(f"{after} used")

    before = _own_amount(settled.used_before, spool_id)

    if before == after:
        return sentence_case(f"{after} used, as before")

    return sentence_case(f"{before} to {after} used")


def _own_amount(used: Sequence[UsedFilament], spool_id: UUID) -> str:
    totals = _per_used_spool(used)

    if spool_id not in totals:
        return "none"

    grams = totals[spool_id]

    return "an unknown amount" if grams is None else amount(grams)
