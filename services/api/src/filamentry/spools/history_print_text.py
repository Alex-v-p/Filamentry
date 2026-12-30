"""What the history says about the filament a print used."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from string.templatelib import Template
from uuid import UUID

from filamentry.activity.contracts import Actor, LinkedItem, Wording
from filamentry.activity.sentences import amount
from filamentry.spools.contracts import PrintChanges
from filamentry.spools.history_format import (
    balances,
    in_code_order,
    joined,
    known_amount,
    sentence_case,
    spool_item,
    who,
)
from filamentry.spools.history_reservation_text import (
    HeldFilament,
    held_items,
    not_in,
    reserved_while_unknown,
)
from filamentry.spools.history_text import Words
from filamentry.spools.models import Spool

# --- What a print used ----------------------------------------------------------------------------


@dataclass(frozen=True)
class UsedFilament:
    spool: Spool | None
    grams: Decimal | None
    # Of unknown grams, the part that is known.
    at_least_g: Decimal | None = None
    estimated: bool = False


@dataclass(frozen=True)
class SettledPrint:
    """A confirmation or a correction. ``used_before`` None: nothing was confirmed yet."""

    attempt_id: UUID
    label: str | None
    also: PrintChanges
    used_before: Sequence[UsedFilament] | None
    used_after: Sequence[UsedFilament]
    # Per spool the settlement touched, what was left on it.
    left_before: Mapping[UUID, Decimal | None]
    left_after: Mapping[UUID, Decimal | None]
    # Reservations that ended on spools the print did not use after all.
    released: Sequence[HeldFilament]
    # Reservations that stay, because it is unknown what the print used.
    kept: Sequence[HeldFilament]
    # The owner moved these lines, of one or more other spools, to this one.
    moved_to: Spool | None = None
    moved_lines: Sequence[UsedFilament] = ()

    @property
    def called(self) -> Wording | LinkedItem:
        if self.also.called is not None:
            return self.also.called

        return LinkedItem("attempt", self.attempt_id, self.label) if self.label else "a print"


def print_settled(actor: Actor, settled: SettledPrint, *, usage_only: bool = False) -> Words:
    reserved = reserved_while_unknown(settled.kept)

    if usage_only and settled.used_before is None:
        return Words(
            sentence=t"Saved filament use for {settled.called}",
            detail=joined([t"{_used(settled.used_after)} used.", reserved]),
            items=_print_items(actor, settled, t"saved filament use for {settled.called}"),
        )

    if settled.used_before is None:
        return Words(
            sentence=t"Saved the result of {settled.called}",
            detail=joined([settled.also.result, t"{_used(settled.used_after)} used.", reserved]),
            items=_print_items(actor, settled, t"saved the result of {settled.called}"),
        )

    corrected = _the_print(settled)
    moved = _moved_filament(settled)

    if moved is not None:
        return Words(
            sentence=(
                t"Moved {moved.how_much} of {settled.called}"
                t" from {[spool_item(one) for one in moved.sources]} to {spool_item(moved.target)}"
            ),
            detail=joined(_left_change(settled) or ["What is left stays the same."]),
            items=_print_items(actor, settled, t"corrected {corrected}"),
            can_be_undone=True,
        )

    return Words(
        sentence=t"Corrected {corrected}",
        detail=joined(
            [
                settled.also.result,
                *_usage_change(settled, settled.used_before),
                reserved,
            ]
        ),
        items=_print_items(actor, settled, t"corrected {corrected}"),
    )


@dataclass(frozen=True)
class MovedFilament:
    how_much: str
    sources: Sequence[Spool]
    target: Spool


def _moved_filament(settled: SettledPrint) -> MovedFilament | None:
    """The same grams, but some of them from another spool: a swap that was told later.

    None when the caller changed more: the entry is undone as a whole, and spools can only take
    back the grams.
    """
    if settled.also.result is not None or settled.also.changes:
        return None

    if settled.moved_to is not None and settled.moved_lines:
        from_spools = {line.spool.id: line.spool for line in settled.moved_lines if line.spool}
        how_much = _amount_of(settled.moved_lines, unknown="the filament")

        return MovedFilament(how_much, in_code_order(from_spools), settled.moved_to)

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

    return MovedFilament(amount(grams), [spools[source_id]], spools[target_id])


def _the_print(settled: SettledPrint) -> Wording:
    if settled.also.called is not None:
        return t"the print of {settled.called}"

    return t"the print {settled.called}" if settled.label else "a print"


def _usage_change(settled: SettledPrint, before: Sequence[UsedFilament]) -> list[Wording]:
    """Old to new. Where a line came from can change too, or its place around a weighing."""
    old = _per_used_spool(before)
    new = _per_used_spool(settled.used_after)

    old_told = _told_per_spool(before)
    new_told = _told_per_spool(settled.used_after)

    if old == new and old_told == new_told:
        if settled.left_before == settled.left_after:
            return ["The grams stay the same."]

        return ["The grams stay the same.", *_left_change(settled)]

    if len(old) == 1 and old.keys() == new.keys():
        [spool_id] = old
        change = f"{old_told[spool_id]} to {new_told[spool_id]}."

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


def _told_per_spool(used: Sequence[UsedFilament]) -> dict[UUID | None, str]:
    """ "9 g", "at least 9 g" or "unknown": two unknown totals can still differ in what is known."""
    return {
        spool_id: _amount_on(used, spool_id, unknown=known_amount(None))
        for spool_id in _per_used_spool(used)
    }


def _used(used: Sequence[UsedFilament], *, starts: bool = True) -> list[Template]:
    """ "135.23 g of Black B B-01 and 9 g of an unknown spool". ``starts``: begins a sentence."""
    totals = _per_used_spool(used)
    spools = {line.spool.id: line.spool for line in used if line.spool is not None}
    order = [spool.id for spool in in_code_order(spools)]
    pieces: list[Template] = []

    for spool_id in [*order, None]:
        if spool_id not in totals:
            continue

        how_much = _amount_on(used, spool_id)
        source = "an unknown spool" if spool_id is None else spool_item(spools[spool_id])
        first = starts and not pieces
        pieces.append(t"{sentence_case(how_much) if first else how_much} of {source}")

    return pieces


def _print_items(actor: Actor, settled: SettledPrint, own: Wording) -> tuple[LinkedItem, ...]:
    """The print, and every spool it used, used before the correction, or no longer reserves."""
    lines = [*(settled.used_before or ()), *settled.used_after]
    used = {line.spool.id: line.spool for line in lines if line.spool is not None}
    released = [held for held in settled.released if held.spool.id not in used]
    kept = [held for held in not_in(settled.kept, released) if held.spool.id not in used]
    own_sentence = t"{who(actor)} {own}"

    return (
        LinkedItem("attempt", settled.attempt_id, settled.label),
        *(
            spool_item(spool, own_sentence, _own_usage(settled, spool.id))
            for spool in in_code_order(used)
        ),
        *held_items(released, "Not used. Its {} is free again", own_sentence),
        *held_items(kept, "Its {} stays reserved", own_sentence),
        *settled.also.items,
    )


def _own_usage(settled: SettledPrint, spool_id: UUID) -> str:
    after = _own_amount(settled.used_after, spool_id)

    if settled.used_before is None:
        return sentence_case(f"{after} used")

    before = _own_amount(settled.used_before, spool_id)

    if before == after:
        return sentence_case(f"{after} used, as before")

    return sentence_case(f"{before} to {after} used")


def _own_amount(used: Sequence[UsedFilament], spool_id: UUID) -> str:
    if spool_id not in _per_used_spool(used):
        return "none"

    return _amount_on(used, spool_id)


def _amount_on(
    used: Sequence[UsedFilament], spool_id: UUID | None, *, unknown: str = "an unknown amount"
) -> str:
    """ "9 g", or "at least 9 g" when a move left only that known."""
    lines = [line for line in used if (line.spool.id if line.spool else None) == spool_id]

    return _amount_of(lines, unknown=unknown)


def _amount_of(lines: Sequence[UsedFilament], *, unknown: str) -> str:
    """All of these lines together."""
    known = [line.grams for line in lines if line.grams is not None]

    prefix = "≈" if any(line.estimated and line.grams is not None for line in lines) else ""
    if len(known) == len(lines):
        return prefix + amount(sum(known, Decimal(0)))

    if any(line.at_least_g is not None for line in lines) or any(known):
        at_least = [line.at_least_g for line in lines if line.grams is None and line.at_least_g]

        return f"at least {prefix}{amount(sum([*known, *at_least], Decimal(0)))}"

    return unknown
