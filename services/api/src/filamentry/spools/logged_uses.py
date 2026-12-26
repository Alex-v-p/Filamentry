"""From which slots a print that was logged by hand used its filament. Pure.

No printer said anything about it. The owner names its spool, or not, and that is the answer for
every change of a slot that was entered by then. A change that is entered afterwards can bring
another spool (D6, "Which lines" and route 37). This is worked out at every read, so that a slot
change and its undo count at once.
"""

from collections.abc import Collection, Sequence
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from filamentry.spools.contracts import SlotKind
from filamentry.spools.models import SlotInterval, Spool
from filamentry.spools.print_contracts import KnownContent, PrintUse
from filamentry.spools.print_spools import PrintStretch, certain_spools, overlaps

type _Place = tuple[SlotKind, int | None]


def with_slots(
    uses: Sequence[PrintUse],
    stretch: PrintStretch,
    slots: Sequence[SlotInterval],
    stock: Collection[Spool],
) -> tuple[PrintUse, ...]:
    """These filaments, each with the slot of its spool, and one more for every slot from which
    another spool joined. Those of a print that wasn't logged by hand stay as they are.

    Every spool comes once: one that comes with the slot of another filament isn't told again.
    """
    if stretch.looked_from is None:
        return tuple(uses)

    in_slots = [row for row in slots if row.slot_kind != SlotKind.UNKNOWN]
    during = [row for row in in_slots if overlaps(row, stretch.looked_from, stretch.ended_by)]
    placed = [_in_slot_at_start(use, stretch, in_slots) for use in uses]
    taken: set[tuple[SlotKind | None, int | None]] = {
        (use.slot_kind, use.channel) for use in placed if use.slot_kind is not None
    }
    named = {use.chosen_spool_id for use in uses if use.chosen_spool_id is not None}
    found: list[PrintUse] = []

    for use in placed:
        if use.known_when_named is None or use.slot_kind is not None:
            found.append(use)
            continue

        in_a_slot = [one for one in (*placed, *found) if one.slot_kind is not None]

        if any(_tells_of(one, use, stretch, slots, stock) for one in in_a_slot):
            continue

        joining = [
            in_slot
            for in_slot in _joining(use, named, stretch.looked_from, during)
            if _brings_a_spool(in_slot, stretch, slots, stock)
        ]
        # An estimate is for the whole print, so it says nothing once the spool was changed.
        found.append(replace(use, estimate_g=None) if joining else use)

        for in_slot in joining:
            if (in_slot.slot_kind, in_slot.channel) not in taken:
                found.append(in_slot)
                taken.add((in_slot.slot_kind, in_slot.channel))

    return tuple(found)


def _in_slot_at_start(
    use: PrintUse, stretch: PrintStretch, in_slots: Sequence[SlotInterval]
) -> PrintUse:
    """A named spool that was in a slot when the print began printed from there."""
    began_at = stretch.began_at

    if use.known_when_named is None or use.chosen_spool_id is None or began_at is None:
        return use

    for row in in_slots:
        was_there = row.loaded_from <= began_at and (
            row.loaded_until is None or row.loaded_until > began_at
        )

        if was_there and row.spool_id == use.chosen_spool_id:
            return replace(
                use, slot_kind=SlotKind(row.slot_kind), channel=row.channel, chosen_spool_id=None
            )

    return use


def _joining(
    use: PrintUse,
    named: Collection[UUID],
    looked_from: datetime,
    during: Sequence[SlotInterval],
) -> list[PrintUse]:
    """The slots from which another spool can have joined this filament.

    The one in which its own spool was put during the print. Without one, a swap in any slot may be
    of this print (D4, "Spool changed in the middle of a print"), but a slot that had another one of
    the ``named`` spools goes with that spool.
    """
    of_spool = {
        _place(row)
        for row in during
        if row.spool_id is not None and row.spool_id == use.chosen_spool_id
    }
    of_others = {_place(row) for row in during if row.spool_id in named}
    places = of_spool or {_place(row) for row in during} - of_others
    joining = []

    for kind, channel in sorted(places, key=str):
        rows = [row for row in during if _place(row) == (kind, channel)]
        known = {
            KnownContent(kind, channel, row.spool_id, row.loaded_from)
            for row in rows
            if row.spool_id is not None
            # Its own spool is told already. When nobody said that it printed from here, only what
            # was changed during the print counts.
            and (
                row.spool_id == use.chosen_spool_id
                or (not of_spool and row.loaded_from <= looked_from)
            )
        }

        if use.chosen_spool_id is None:
            # Its spool is unknown already, so a slot that becomes unknown adds nothing.
            known |= {
                KnownContent(kind, channel, None, row.loaded_until)
                for row in rows
                if row.loaded_until is not None
            }

        joining.append(
            replace(
                use,
                slot_kind=kind,
                channel=channel,
                estimate_g=None,
                chosen_spool_id=None,
                known_when_named=(*(use.known_when_named or ()), *known),
            )
        )

    return joining


def _tells_of(
    in_slot: PrintUse,
    use: PrintUse,
    stretch: PrintStretch,
    slots: Sequence[SlotInterval],
    stock: Collection[Spool],
) -> bool:
    """Whether the spool that the owner named for ``use`` comes with this slot already."""
    if use.chosen_spool_id is None:
        return False

    found = certain_spools(in_slot, stretch, slots, stock)

    return any(spool.spool_id == use.chosen_spool_id for spool in found.spools)


def _brings_a_spool(
    in_slot: PrintUse,
    stretch: PrintStretch,
    slots: Sequence[SlotInterval],
    stock: Collection[Spool],
) -> bool:
    found = certain_spools(in_slot, stretch, slots, stock)

    return bool(found.spools) or found.has_gap


def _place(row: SlotInterval) -> _Place:
    return SlotKind(row.slot_kind), row.channel
