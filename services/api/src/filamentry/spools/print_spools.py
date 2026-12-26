"""Which spools a print uses or may use, from what the owner said was in the slots.

Pure: works on loaded rows. The rules are those of D4, "Slots": a spool that was in a used slot
during the print certainly took part. For a stretch in which nobody knows what was in the slot,
every spool of the same kind that fits and isn't in another known slot may be the one.

The owner names the spool of a print that is logged by hand. The slots then only add what the owner
says about them afterwards (``PrintUse.known_when_named``).
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from filamentry.core.colours import colour_name
from filamentry.spools.contracts import SlotKind
from filamentry.spools.models import SlotInterval, Spool
from filamentry.spools.print_contracts import KnownContent, PrintUse


@dataclass(frozen=True)
class PrintStretch:
    """When a print ran, as far as anybody knows.

    ``looked_from`` is where to start looking in the slots: the start, or else the first moment it
    was certainly there. ``began_at`` None: the start is unknown. ``ended_by`` None: it runs.
    """

    looked_from: datetime | None
    began_at: datetime | None
    ended_by: datetime | None


@dataclass(frozen=True)
class SpoolInPrint:
    """One spool for one filament of a print.

    ``is_certain`` False: only one of those it may be. ``began_at`` is the earliest moment at which
    this spool can have joined, None when that is unknown. It lies before ``in_slot_from`` when
    nobody knew until then what was in the slot. ``estimate_g`` is only there when it says what this
    spool gives.
    """

    spool_id: UUID
    use: PrintUse
    is_certain: bool
    began_at: datetime | None
    joined_during: bool = False
    estimate_g: Decimal | None = None
    in_slot_from: datetime | None = None
    in_slot_until: datetime | None = None


@dataclass(frozen=True)
class UseOfSpools:
    """``has_gap``: for a part of the print, nobody knows which spool it was.

    ``gap_began_at`` is when the first such part began: with the print, whose start can be unknown
    (None), or later. A spool that may be the one can't have joined before it. ``has_gap_since``: a
    slot became unknown after the print had begun.
    """

    spools: tuple[SpoolInPrint, ...]
    has_gap: bool
    gap_began_at: datetime | None = None
    has_gap_since: bool = False


def uses_with_swaps(
    use: PrintUse, stretch: PrintStretch, slots: Sequence[SlotInterval], stock: Collection[Spool]
) -> tuple[PrintUse, ...]:
    """This filament, and one more for every slot from which another spool joined it.

    More than one only for a spool that the owner named while it was in no known slot at the start
    of the print. It printed from the slot in which it was put during the print. Without one, a swap
    in any slot may be of this print (D4, "Spool changed in the middle of a print").
    """
    chosen_id = use.chosen_spool_id

    if chosen_id is None or use.known_when_named is None or stretch.looked_from is None:
        return (use,)

    during = [row for row in slots if _overlaps(row, stretch.looked_from, stretch.ended_by)]
    of_chosen = {
        (row.slot_kind, row.channel)
        for row in during
        if row.spool_id == chosen_id and row.slot_kind != SlotKind.UNKNOWN
    }
    places = of_chosen or {
        (row.slot_kind, row.channel) for row in during if row.slot_kind != SlotKind.UNKNOWN
    }
    joining = []

    for slot_kind, channel in sorted(places, key=str):
        kind = SlotKind(slot_kind)
        known = {*use.known_when_named, KnownContent(kind, channel, chosen_id)}

        if not of_chosen:
            # Nobody said that it printed from here, so only what was changed during it counts.
            known |= {
                KnownContent(kind, channel, row.spool_id)
                for row in during
                if (row.slot_kind, row.channel) == (slot_kind, channel)
                and row.spool_id is not None
                and row.loaded_from <= stretch.looked_from
            }

        in_slot = replace(
            use,
            slot_kind=kind,
            channel=channel,
            estimate_g=None,
            chosen_spool_id=None,
            known_when_named=tuple(known),
        )
        found = certain_spools(in_slot, stretch, slots, stock)

        if found.spools or found.has_gap:
            joining.append(in_slot)

    # An estimate is for the whole print, so it says nothing once the spool was changed.
    return (replace(use, estimate_g=None), *joining) if joining else (use,)


def certain_spools(
    use: PrintUse, stretch: PrintStretch, slots: Sequence[SlotInterval], stock: Collection[Spool]
) -> UseOfSpools:
    """The spools that surely gave this filament. ``stock``: every spool of the print's kind."""
    by_id = {spool.id: spool for spool in stock}

    chosen = None if use.chosen_spool_id is None else by_id.get(use.chosen_spool_id)

    if chosen is not None:
        spool = SpoolInPrint(
            chosen.id,
            use,
            is_certain=True,
            began_at=stretch.began_at,
            estimate_g=use.estimate_g if _is_of(chosen, use) else None,
        )

        return UseOfSpools((spool,), has_gap=False)

    if use.slot_kind is None or stretch.looked_from is None:
        return UseOfSpools((), has_gap=True, gap_began_at=stretch.began_at)

    return _in_slot(use, stretch, stretch.looked_from, slots, by_id)


def _in_slot(
    use: PrintUse,
    stretch: PrintStretch,
    looked_from: datetime,
    slots: Sequence[SlotInterval],
    stock: dict[UUID, Spool],
) -> UseOfSpools:
    found: dict[UUID, SpoolInPrint] = {}
    known_until: datetime | None = looked_from
    # When each part began of which nobody knows the spool.
    gaps: list[datetime] = []
    was_emptied = False
    is_named = use.known_when_named is not None
    known = {
        one.spool_id
        for one in use.known_when_named or ()
        if (one.slot_kind, one.channel) == (use.slot_kind, use.channel)
    }

    def add_gap(began: datetime) -> None:
        is_answered = is_named and (began <= looked_from or None in known)

        if not is_answered:
            gaps.append(began)

    for row in slots:
        if not (_is_slot(row, use) and _overlaps(row, looked_from, stretch.ended_by)):
            continue

        unknown_from = (
            known_until if known_until is not None and row.loaded_from > known_until else None
        )

        if unknown_from is not None:
            add_gap(unknown_from)

        if row.spool_id is None:
            # Emptied during the print: the one that is put in next joins. Empty from the start:
            # it must have used something that nobody told.
            if not found and not is_named:
                add_gap(row.loaded_from)

            was_emptied = True
        elif is_named and row.spool_id in known:
            # The owner knew this one when naming the spool of the print.
            pass
        elif row.spool_id not in stock:
            add_gap(row.loaded_from)
        else:
            joined_during = row.loaded_from > looked_from
            began_at = row.loaded_from if joined_during else stretch.began_at

            if unknown_from is not None and not row.has_entered_start:
                unknown_since = stretch.began_at if unknown_from <= looked_from else unknown_from
                left_at = _left_another_slot(row, use, slots)
                # Naming the spool doesn't say when it went in: it can have been there since nobody
                # knew. So a weighing in between isn't surely from before it joined.
                was_elsewhere = left_at is not None and left_at > unknown_from
                began_at = left_at if was_elsewhere else unknown_since

            found.setdefault(
                row.spool_id,
                SpoolInPrint(
                    row.spool_id,
                    use,
                    is_certain=True,
                    began_at=began_at,
                    joined_during=joined_during,
                    in_slot_from=row.loaded_from if joined_during else None,
                    in_slot_until=_left_during(row, stretch),
                ),
            )

        known_until = row.loaded_until

    if known_until is not None and (stretch.ended_by is None or known_until < stretch.ended_by):
        add_gap(known_until)

    spools = tuple(found.values())

    # An estimate is for the whole print, so it says nothing once the spool was changed.
    if len(spools) == 1 and not (gaps or was_emptied) and _is_of(stock[spools[0].spool_id], use):
        [only] = spools
        spools = (
            SpoolInPrint(
                only.spool_id,
                use,
                is_certain=True,
                began_at=only.began_at,
                estimate_g=use.estimate_g,
            ),
        )

    if not gaps:
        return UseOfSpools(spools, has_gap=False)

    is_from_the_start = gaps[0] <= looked_from

    return UseOfSpools(
        spools,
        has_gap=True,
        gap_began_at=stretch.began_at if is_from_the_start else gaps[0],
        has_gap_since=any(began > looked_from for began in gaps),
    )


def possible_spools(
    use: PrintUse,
    stretch: PrintStretch,
    slots: Sequence[SlotInterval],
    stock: Collection[Spool],
    besides: Collection[UUID],
    *,
    began_at: datetime | None,
) -> list[SpoolInPrint]:
    """Every spool that may have given this filament, without those in ``besides``.

    ``began_at`` is the earliest moment at which one of them can have joined.
    """
    elsewhere: set[UUID | None] = set()

    # When the slot itself isn't known, no slot counts as another one.
    if use.slot_kind is not None:
        elsewhere = {
            row.spool_id
            for row in slots
            if row.slot_kind != SlotKind.UNKNOWN
            and not _is_slot(row, use)
            and _was_there_at_the_end(row, stretch.ended_by)
        }

    return [
        SpoolInPrint(spool.id, use, is_certain=False, began_at=began_at)
        for spool in stock
        if spool.retired_at is None
        and spool.id not in elsewhere
        and spool.id not in besides
        and _may_be_of(spool, use)
    ]


def _is_slot(row: SlotInterval, use: PrintUse) -> bool:
    return (row.slot_kind, row.channel) == (use.slot_kind, use.channel)


def _overlaps(row: SlotInterval, start: datetime, end: datetime | None) -> bool:
    starts_in_time = end is None or row.loaded_from < end

    return starts_in_time and (row.loaded_until is None or row.loaded_until > start)


def _left_another_slot(
    joined: SlotInterval, use: PrintUse, slots: Sequence[SlotInterval]
) -> datetime | None:
    """When this spool left the last known other slot that it was in before this one."""
    left = [
        row.loaded_until
        for row in slots
        if row.spool_id == joined.spool_id
        and row.slot_kind != SlotKind.UNKNOWN
        and not _is_slot(row, use)
        and row.loaded_until is not None
        and row.loaded_until <= joined.loaded_from
    ]

    return max(left, default=None)


def _was_there_at_the_end(row: SlotInterval, end: datetime | None) -> bool:
    if end is not None and row.loaded_from >= end:
        return False

    return row.loaded_until is None or (end is not None and row.loaded_until >= end)


def _left_during(row: SlotInterval, stretch: PrintStretch) -> datetime | None:
    until = row.loaded_until
    stayed = until is None or (stretch.ended_by is not None and until >= stretch.ended_by)

    return None if stayed else until


def _same(one: str | None, other: str | None) -> bool:
    return one is not None and other is not None and one.casefold() == other.casefold()


def _is_of(spool: Spool, use: PrintUse) -> bool:
    """Certainly the filament of the plate. Colours are compared by name, never by code."""
    return _same(spool.material, use.material) and _same(
        colour_name(spool.colour_name, spool.colour_hex),
        colour_name(use.colour_name, use.colour_hex),
    )


def _may_be_of(spool: Spool, use: PrintUse) -> bool:
    """What isn't known leaves no spool out."""
    wanted = colour_name(use.colour_name, use.colour_hex)
    colour = colour_name(spool.colour_name, spool.colour_hex)
    fits_colour = wanted is None or colour is None or _same(colour, wanted)

    return fits_colour and (use.material is None or _same(spool.material, use.material))
