"""Which spools a print uses or may use, from what the owner said was in the slots.

Pure: works on loaded rows. The rules are those of D4, "Slots": a spool that was in a used slot
during the print certainly took part. For a stretch in which nobody knows what was in the slot,
every spool of the same kind that fits and isn't in another known slot may be the one.

The owner names the spool of a print that is logged by hand, so that has a rule of its own
(``logged_uses``).
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from filamentry.core.colours import colour_name
from filamentry.spools.contracts import SlotKind
from filamentry.spools.models import SlotInterval, Spool
from filamentry.spools.print_contracts import PrintUse


@dataclass(frozen=True)
class PrintStretch:
    """When a print ran, as far as anybody knows.

    ``looked_from`` is where to start looking in the slots: the start, or else the first moment it
    was certainly there. ``began_at`` None: the start is unknown. ``ended_by`` None: it runs.
    ``not_before``: with an unknown start, the print can have begun at any time after this. None:
    don't look at what was in the slots before ``looked_from``.
    """

    looked_from: datetime | None
    began_at: datetime | None
    ended_by: datetime | None
    not_before: datetime | None = None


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
    # It went in the slot during the print, or may have. Of a print logged by hand also one that
    # left it during the print, or that an undo brought back (``logged_uses``).
    joined_during: bool = False
    estimate_g: Decimal | None = None
    in_slot_from: datetime | None = None
    in_slot_until: datetime | None = None
    # The start depends on an incoming swap whose time the owner hasn't given yet.
    provisional_start: bool = False


@dataclass(frozen=True)
class UseOfSpools:
    """``has_gap``: for a part of the print, nobody knows which spool it was.

    ``gap_began_at`` is when the first such part began: with the print, whose start can be unknown
    (None), or later. A spool that may be the one can't have joined before it. ``has_gap_since``: a
    slot became unknown after the print had begun.

    ``uncertain_swaps`` names the spools on both sides of any plausible swap with a withdrawn or
    unspecified time. ``unanswered_swaps`` leaves out spools for which the owner gave grams.
    """

    spools: tuple[SpoolInPrint, ...]
    has_gap: bool
    gap_began_at: datetime | None = None
    has_gap_since: bool = False
    uncertain_swaps: tuple[UUID, ...] = ()
    unanswered_swaps: tuple[UUID, ...] = ()


def certain_spools(
    use: PrintUse,
    stretch: PrintStretch,
    slots: Sequence[SlotInterval],
    stock: Collection[Spool],
    *,
    answered: Collection[UUID] = (),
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

    here = sorted((row for row in slots if _is_slot(row, use)), key=lambda row: row.loaded_from)
    recorded = _in_slot(use, stretch, stretch.looked_from, here, by_id, slots)

    return with_uncertain_swaps(use, recorded, stretch, slots, by_id, answered=answered)


def _in_slot(
    use: PrintUse,
    stretch: PrintStretch,
    looked_from: datetime,
    slots: Sequence[SlotInterval],
    stock: dict[UUID, Spool],
    all_slots: Sequence[SlotInterval],
) -> UseOfSpools:
    found: dict[UUID, SpoolInPrint] = {}
    known_until: datetime | None = looked_from
    # When each part began of which nobody knows the spool.
    gaps: list[datetime] = []
    was_emptied = False

    for row in slots:
        if not (_is_slot(row, use) and overlaps(row, looked_from, stretch.ended_by)):
            continue

        unknown_from = (
            known_until if known_until is not None and row.loaded_from > known_until else None
        )

        if unknown_from is not None:
            gaps.append(unknown_from)

        if row.spool_id is None:
            # Emptied during the print: the one that is put in next joins. Empty from the start:
            # it must have used something that nobody told.
            if not found:
                gaps.append(row.loaded_from)

            was_emptied = True
        elif row.spool_id not in stock:
            gaps.append(row.loaded_from)
        else:
            joined_during = row.loaded_from > looked_from
            began_at = row.loaded_from if joined_during else stretch.began_at

            if unknown_from is not None and not row.has_entered_start:
                unknown_since = stretch.began_at if unknown_from <= looked_from else unknown_from
                left_at = left_another_slot(row, all_slots)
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
                    in_slot_until=left_during(row, stretch),
                ),
            )

        known_until = row.loaded_until

    if known_until is not None and (stretch.ended_by is None or known_until < stretch.ended_by):
        gaps.append(known_until)

    spools = (*_there_before(use, stretch, looked_from, slots, stock, found), *found.values())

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


def _there_before(
    use: PrintUse,
    stretch: PrintStretch,
    looked_from: datetime,
    slots: Sequence[SlotInterval],
    stock: dict[UUID, Spool],
    found: dict[UUID, SpoolInPrint],
) -> list[SpoolInPrint]:
    """The spools that left the slot before the print was first seen. Its start is unknown, so the
    swap may lie inside it (D4, "it may lie on both sides"). ``found``: those in the slot since; one
    that took the place of an earlier one joined at that moment.

    ASSUMPTION(unknown-before-first-seen): only named spools join this way. A time in which the slot
    was empty or unknown, before the print was first seen, adds no "Unknown spool".
    """
    if stretch.began_at is not None or stretch.not_before is None:
        return []

    earlier = [
        row
        for row in slots
        if _is_slot(row, use)
        and row.spool_id in stock
        and row.loaded_until is not None
        and stretch.not_before < row.loaded_until <= looked_from
    ]
    left_at = {row.loaded_until for row in earlier if row.spool_id not in found}

    for row in slots:
        if (
            _is_slot(row, use)
            and row.spool_id in found
            and row.loaded_from <= looked_from
            and row.loaded_from in left_at
            and not found[row.spool_id].joined_during
        ):
            found[row.spool_id] = replace(
                found[row.spool_id],
                began_at=row.loaded_from,
                joined_during=True,
                in_slot_from=row.loaded_from,
            )

    return [
        SpoolInPrint(
            row.spool_id,
            use,
            is_certain=True,
            began_at=None,
            in_slot_until=row.loaded_until,
        )
        for row in {row.spool_id: row for row in earlier}.values()
        if row.spool_id is not None and row.spool_id not in found
    ]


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


def overlaps(row: SlotInterval, start: datetime, end: datetime | None) -> bool:
    starts_in_time = end is None or row.loaded_from < end

    return starts_in_time and (row.loaded_until is None or row.loaded_until > start)


def with_uncertain_swaps(
    use: PrintUse,
    recorded: UseOfSpools,
    stretch: PrintStretch,
    slots: Sequence[SlotInterval],
    stock_ids: Collection[UUID],
    *,
    answered: Collection[UUID],
) -> UseOfSpools:
    """Resolve the two sides of a swap whose time the owner hasn't given.

    The saved time places the row in slot history. For a print, the swap could have taken place
    any time since the last definite content, bounded by when the new spool left another slot.
    When the print meets that window, both sides can have given filament. A weighing can
    therefore be during use even when it predates the saved time. The owner answers per spool.
    """
    if use.slot_kind in (None, SlotKind.UNKNOWN) or use.chosen_spool_id is not None:
        return recorded

    start = stretch.began_at or stretch.not_before or stretch.looked_from
    if start is None:
        return recorded

    here = sorted((row for row in slots if _is_slot(row, use)), key=lambda row: row.loaded_from)
    end = stretch.ended_by
    known_to_owner = {
        (one.slot_kind, one.channel, one.spool_id, one.since) for one in use.known_when_named or ()
    }
    found = {spool.spool_id: spool for spool in recorded.spools}
    uncertain: dict[UUID, None] = {}
    previous: SlotInterval | None = None
    earliest_swap: datetime | None = None

    for row in here:
        connected = previous is not None and previous.loaded_until == row.loaded_from
        beside = previous.spool_id if connected and previous is not None else None
        earliest_swap = _earliest_slot_start(row, previous, earliest_swap, slots)

        if row.since_unknown and row.spool_id is not None and row.spool_id in stock_ids:
            began_at = None
            if stretch.began_at is not None or (
                earliest_swap is not None and earliest_swap > start
            ):
                began_at = max(start, earliest_swap) if earliest_swap is not None else start

            reaches_print = (
                start < row.loaded_from
                and (end is None or earliest_swap is None or earliest_swap < end)
                and (earliest_swap is None or earliest_swap < row.loaded_from)
                and (row.loaded_until is None or row.loaded_until > start)
            )
            was_named = (
                row.slot_kind,
                row.channel,
                row.spool_id,
                row.loaded_from,
            ) in known_to_owner

            if reaches_print and not was_named:
                if beside is not None and beside in found:
                    uncertain[beside] = None

                spool = found.get(row.spool_id)
                if spool is None:
                    found[row.spool_id] = SpoolInPrint(
                        row.spool_id,
                        use,
                        is_certain=True,
                        began_at=began_at,
                        provisional_start=True,
                    )
                # An in-print loading after a known Empty keeps its own
                # position relative to the scale (D4, criterion 53).
                elif not (connected and previous is not None and previous.spool_id is None):
                    earlier = (
                        None
                        if began_at is None or spool.began_at is None
                        else min(began_at, spool.began_at)
                    )
                    found[row.spool_id] = replace(
                        spool,
                        began_at=earlier,
                        provisional_start=(
                            spool.provisional_start
                            or spool.in_slot_from == row.loaded_from
                            or earlier != spool.began_at
                        ),
                    )

                uncertain[row.spool_id] = None

        previous = row

    if not uncertain:
        return recorded

    return replace(
        recorded,
        spools=tuple(replace(spool, estimate_g=None) for spool in found.values()),
        uncertain_swaps=tuple(uncertain),
        unanswered_swaps=tuple(spool_id for spool_id in uncertain if spool_id not in answered),
    )


def _earliest_slot_start(
    row: SlotInterval,
    previous: SlotInterval | None,
    previous_bound: datetime | None,
    slots: Sequence[SlotInterval],
) -> datetime | None:
    """The lower bound implied by adjacent slot facts, including a move from another slot."""
    connected = previous is not None and previous.loaded_until == row.loaded_from

    # Empty fixes when the slot was emptied. Its end is just the saving time
    # when the owner cannot date the next spool.
    if not row.since_unknown:
        return row.loaded_from

    before = previous_bound if connected else (None if previous is None else previous.loaded_until)
    left = left_another_slot(row, slots)

    return max((moment for moment in (before, left) if moment is not None), default=None)


def _same_place(one: SlotInterval, other: SlotInterval) -> bool:
    return (one.printer_id, one.slot_kind, one.channel) == (
        other.printer_id,
        other.slot_kind,
        other.channel,
    )


def left_another_slot(joined: SlotInterval, slots: Sequence[SlotInterval]) -> datetime | None:
    """The earliest plausible departure from the last other known slot."""
    if joined.spool_id is None:
        return None

    previous = [
        row
        for row in slots
        if row.spool_id == joined.spool_id
        and row.slot_kind != SlotKind.UNKNOWN
        and not _same_place(row, joined)
        and row.loaded_until is not None
        and row.loaded_until <= joined.loaded_from
    ]
    if not previous:
        return None

    source = max(previous, key=lambda row: row.loaded_until or row.loaded_from)
    left_at = source.loaded_until
    moved_at_an_unknown_time = (
        joined.since_unknown
        and left_at == joined.loaded_from
        and any(
            row.spool_id is None
            and row.since_unknown
            and row.loaded_from == left_at
            and _same_place(row, source)
            for row in slots
        )
    )
    if not moved_at_an_unknown_time:
        return left_at

    # The paired Empty and loaded rows place the move in history. If the source's start was
    # uncertain too, walk its older facts to find what still bounds the departure.
    if not source.since_unknown:
        return source.loaded_from

    bound = None
    prior = None
    for row in sorted(slots, key=lambda one: one.loaded_from):
        if _same_place(row, source) and row.loaded_from <= source.loaded_from:
            bound = _earliest_slot_start(row, prior, bound, slots)
            prior = row

    return bound


def _was_there_at_the_end(row: SlotInterval, end: datetime | None) -> bool:
    if end is not None and row.loaded_from >= end:
        return False

    return row.loaded_until is None or (end is not None and row.loaded_until >= end)


def left_during(row: SlotInterval, stretch: PrintStretch) -> datetime | None:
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

    # A missing material cannot prove suitability, but it cannot rule out past use either.
    return fits_colour and (
        use.material is None or spool.material is None or _same(spool.material, use.material)
    )
