"""Which spools a print that was logged by hand used or may have used. Pure.

No printer said anything about it, so its slots are never known for sure. This module finds the
slots the print may use and applies the same uncertain-swap rule as a reported print.
"""

from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from filamentry.spools.contracts import SlotKind
from filamentry.spools.models import SlotInterval, Spool
from filamentry.spools.print_contracts import KnownContent, PrintUse
from filamentry.spools.print_spools import (
    PrintStretch,
    SpoolInPrint,
    UseOfSpools,
    certain_spools,
    left_another_slot,
    left_during,
    overlaps,
    with_uncertain_swaps,
)

type Place = tuple[SlotKind, int | None]
type Filament = tuple[PrintUse, UseOfSpools]


def spools_of_logged(
    uses: Sequence[PrintUse],
    stretch: PrintStretch,
    slots: Sequence[SlotInterval],
    stock: Collection[Spool],
    *,
    answered: Callable[[PrintUse], Collection[UUID]] | None = None,
) -> list[Filament]:
    """The filaments of a print logged by hand, each with its spools.

    THE RULE. The owner names the spools of the print. That is the answer for everything that was
    entered about the slots by then (``PrintUse.known_when_named``). Beside the named spools, the
    print has every spool and every unknown content that is *news* in a slot that it *may use*:

    1. *May use.* When a named spool was in a slot while the print was certainly going on, the print
       used that slot, and any other slot only before that spool went in it. A named spool that was
       in no slot then says nothing about the slots, so any of them may be used the whole time. So
       does a print awaiting its first choice. A blank line beside a named spool supplies no slot
       evidence of its own. When that spool was in no slot during the print
       when it was named either, it stays the answer for whatever was there since before the start:
       then only a spool that went in during the print can be a swap of it (D4, criterion 62).
    2. *During the print.* From its start until its end. With the start unknown, any time before the
       end: the content can lie on both sides of the start.
    3. *News.* What the slot says now, for that time, and what the owner didn't know when naming the
       spools. Content is known as far as it lies inside a known stretch of the same spool in the
       same slot. A known stretch explains one stay only: a spool that left and was put in again is
       news. Unknown content is news when the slot became unknown at a moment during the print that
       wasn't entered yet. It isn't when the slot was unknown from the start of the print, nor when
       it is unknown for longer since that same moment: the owner named the spool in spite of it.

    What the owner answers comes on top of this, in ``open_uses`` for every kind of print. A line of
    a confirmed print is the answer about its spool. The spools on those lines are its answer for
    the whole print too, so it is only opened again (``joined_during``) by news that begins or ends
    inside the print, and by content that the undo of a change brought back for a part of it
    (``SlotInterval.came_back_from``). Any other content for the whole print is the question of
    H33.7.

    One spool comes once. A slot has one filament, with the named spools that were in it at the
    start or that took the place of another named one.
    """
    named = {use.chosen_spool_id for use in uses if use.chosen_spool_id is not None}
    rows = _rows(slots)
    filaments = [_Named.of(use, stretch, rows, named) for use in uses]
    by_id = {spool.id: spool for spool in stock}
    # Keep blank lines in the form, but they cannot extend the slots in
    # which the owner's named spools might have been swapped.
    sources = [each for each in filaments if each.use.chosen_spool_id] or filaments
    news = _news(sources, named, stretch, rows, by_id)
    found: list[Filament] = []
    told: set[Place] = set()

    for filament in filaments:
        changed = [one for place, one in news.items() if filament.may_use(place, one.began)]
        use = filament.use

        # An estimate is for the whole print, so it says nothing once the spool was changed.
        if changed or filament.was_emptied:
            use = replace(use, estimate_g=None)

        if filament.place is None or filament.use.chosen_spool_id not in by_id:
            found.append((use, certain_spools(use, stretch, slots, stock)))
        elif filament.place not in told:
            told.add(filament.place)
            of_slot = [
                one
                for one in filaments
                if one.place == filament.place and one.use.chosen_spool_id in by_id
            ]
            found.append(_in_slot(use, of_slot, news.get(filament.place), stretch, slots, stock))

    for place, one in news.items():
        if place not in told:
            may_be = [each.use for each in sources if each.may_use(place, one.began)]
            found.append(_in_slot(_common(may_be, place), (), one, stretch, slots, stock))

    return _with_slot_uncertainty(found, sources, stretch, rows, by_id, answered)


def _with_slot_uncertainty(
    found: list[Filament],
    named: Sequence[_Named],
    stretch: PrintStretch,
    rows: Sequence[SlotInterval],
    stock_ids: Collection[UUID],
    answered: Callable[[PrintUse], Collection[UUID]] | None,
) -> list[Filament]:
    """Also consider slots whose only evidence of a swap is an unknown start saved later.

    The ordinary slot scan uses recorded times. Its output can lack the whole slot when no
    nominal interval overlaps the print. The owner-named spools still delimit usable slots.
    """
    places = {_place(row) for row in rows if row.since_unknown and row.spool_id is not None}
    by_place = {(use.slot_kind, use.channel): index for index, (use, _) in enumerate(found)}
    represented = {spool.spool_id for _, of_use in found for spool in of_use.spools}
    may_have_swapped: set[UUID] = set()
    start = stretch.began_at or stretch.not_before

    for place in sorted(places, key=str):
        limit = _usable_until(named, place)
        end = min(
            (moment for moment in (stretch.ended_by, limit) if moment is not None), default=None
        )

        if start is not None and end is not None and end <= start:
            continue

        allowed = [one.use for one in named if start is None or one.may_use(place, start)]

        if not allowed:
            continue

        index = by_place.get(place)
        if index is None:
            use, recorded = _common(allowed, place), UseOfSpools((), has_gap=False)
        else:
            use, recorded = found[index]

        projected = with_uncertain_swaps(
            use,
            recorded,
            replace(stretch, ended_by=end),
            rows,
            stock_ids,
            answered=() if answered is None else answered(use),
        )

        if not projected.uncertain_swaps:
            continue

        may_have_swapped.update(
            one.chosen_spool_id for one in allowed if one.chosen_spool_id is not None
        )
        keep = {spool.spool_id for spool in recorded.spools}
        keep.update(
            spool.spool_id for spool in projected.spools if spool.spool_id not in represented
        )
        projected = replace(
            projected,
            spools=tuple(spool for spool in projected.spools if spool.spool_id in keep),
            uncertain_swaps=tuple(spool for spool in projected.uncertain_swaps if spool in keep),
            unanswered_swaps=tuple(spool for spool in projected.unanswered_swaps if spool in keep),
        )
        represented.update(keep)

        if index is not None:
            found[index] = use, projected
        elif projected.spools:
            found.append((use, projected))

    # A named spool with no slot on its line still loses its estimate if it may have swapped.
    return [
        (
            use,
            replace(
                of_use, spools=tuple(replace(spool, estimate_g=None) for spool in of_use.spools)
            ),
        )
        if use.chosen_spool_id in may_have_swapped
        else (use, of_use)
        for use, of_use in found
    ]


# --- 1. Which slots it may use --------------------------------------------------------------------


@dataclass(frozen=True)
class _Named:
    """One filament. ``places``: the slots of its spool during the print. ``only_from``: from then
    on it used no other one; None: its spool was in no slot, so that never holds.

    ``place``: the slot that its line is about. ``joined``: the row with which its spool took the
    place of another named one there. ``has_no_slot``: its spool was in no slot during the print, by
    what is known now and by what was known when it was named.
    """

    use: PrintUse
    places: frozenset[Place]
    only_from: datetime | None
    place: Place | None = None
    joined: SlotInterval | None = None
    was_emptied: bool = False
    has_no_slot: bool = False

    @classmethod
    def of(
        cls,
        use: PrintUse,
        stretch: PrintStretch,
        rows: Sequence[SlotInterval],
        named: Collection[UUID],
    ) -> _Named:
        if use.chosen_spool_id is None or stretch.looked_from is None:
            return cls(use, frozenset(), None)

        # "Somewhere in the printer" doesn't say which slot.
        own = [
            row
            for row in rows
            if row.spool_id == use.chosen_spool_id
            and row.slot_kind != SlotKind.UNKNOWN
            and overlaps(row, stretch.looked_from, stretch.ended_by)
        ]

        if not own:
            return cls(use, frozenset(), None, has_no_slot=not known_places(use, stretch))

        began_at, first = stretch.began_at, own[0]
        places = frozenset(_place(row) for row in own)

        if began_at is not None and first.loaded_from <= began_at:
            was_emptied = any(
                _place(row) == _place(first)
                and row.spool_id is None
                and row.loaded_from > began_at
                and overlaps(row, began_at, stretch.ended_by)
                for row in rows
            )

            return cls(use, places, first.loaded_from, _place(first), was_emptied=was_emptied)

        for row in own:
            took_over = any(
                other.spool_id in named
                and other.spool_id != row.spool_id
                and _place(other) == _place(row)
                and other.loaded_from < row.loaded_from
                and overlaps(other, stretch.looked_from, stretch.ended_by)
                for other in rows
            )

            if took_over:
                return cls(use, places, first.loaded_from, _place(row), joined=row)

        return cls(use, places, first.loaded_from)

    def may_use(self, place: Place, moment: datetime) -> bool:
        """Whether it may use this slot at this moment or later."""
        return self.only_from is None or place in self.places or moment < self.only_from


def known_places(use: PrintUse, stretch: PrintStretch) -> frozenset[Place]:
    """The slots that its spool was in during the print, by what was known when it was named."""
    if use.chosen_spool_id is None or stretch.looked_from is None:
        return frozenset()

    return frozenset(
        (one.slot_kind, one.channel)
        for one in use.known_when_named or ()
        if one.spool_id == use.chosen_spool_id
        and one.slot_kind is not SlotKind.UNKNOWN
        and (stretch.ended_by is None or one.since < stretch.ended_by)
        and (one.until is None or one.until > stretch.looked_from)
    )


# --- 2 and 3. What is news about them -------------------------------------------------------------


@dataclass(frozen=True)
class _News:
    """What a slot turned out to have. ``rows``: with a spool. ``gaps``: when the content became
    unknown. ``began``: the first of all this."""

    rows: tuple[SlotInterval, ...]
    gaps: tuple[datetime, ...]
    began: datetime


def _news(
    filaments: Sequence[_Named],
    named: Collection[UUID],
    stretch: PrintStretch,
    rows: Sequence[SlotInterval],
    stock_ids: Collection[UUID],
) -> dict[Place, _News]:
    known = {one for each in filaments for one in each.use.known_when_named or ()}
    found = {}

    for place in sorted({_place(row) for row in rows}, key=str):
        here = [row for row in rows if _place(row) == place]
        known_here = [one for one in known if (one.slot_kind, one.channel) == place]
        limit = _usable_until(filaments, place)
        new_rows: list[SlotInterval] = []
        gaps: list[datetime] = []

        for row in here:
            during = _during(row.loaded_from, row.loaded_until, stretch, limit)

            if (
                row.spool_id is None
                or row.spool_id in named
                or during is None
                or not _can_join(row, during[0], place, filaments, stretch)
                or _is_known(row, during, here, known_here)
            ):
                continue

            # A sample spool in the slot of an own print, or the other way round: nobody can say
            # which spool it was.
            if row.spool_id in stock_ids:
                new_rows.append(row)
            elif stretch.began_at is None or row.loaded_from > stretch.began_at:
                gaps.append(row.loaded_from)

        known_gaps = {one.since for one in known_here if one.spool_id is None}
        gaps += [
            began
            for began, until in _unknown_after(here)
            if began not in known_gaps
            and _during(began, until, stretch, limit) is not None
            and (stretch.began_at is None or began > stretch.began_at)
        ]

        # Any spool can be the one of a filament without a named spool already.
        if any(one.use.chosen_spool_id is None for one in filaments):
            gaps = []

        if new_rows or gaps:
            began = min([*gaps, *(row.loaded_from for row in new_rows)])
            found[place] = _News(tuple(new_rows), tuple(sorted(gaps)), began)

    return found


def _can_join(
    row: SlotInterval,
    began: datetime,
    place: Place,
    filaments: Sequence[_Named],
    stretch: PrintStretch,
) -> bool:
    """Whether one of the filaments can have come from this spool. ``began``: when the part of the
    row in the print did."""
    went_in_during = stretch.began_at is None or row.loaded_from > stretch.began_at

    return any(
        one.may_use(place, began) and (went_in_during or not one.has_no_slot) for one in filaments
    )


def _is_known(
    row: SlotInterval,
    during: tuple[datetime, datetime | None],
    here: Sequence[SlotInterval],
    known: Iterable[KnownContent],
) -> bool:
    """``during``: the part of this row that matters. ``here``: every row of the slot, in order."""
    began, until = during

    for one in known:
        if one.spool_id is None or one.spool_id != row.spool_id:
            continue

        explained = next(
            (
                other
                for other in here
                if other.spool_id == one.spool_id and overlaps(other, one.since, one.until)
            ),
            None,
        )
        stayed_no_longer = one.until is None or (until is not None and until <= one.until)

        if explained is row and one.since <= began and stayed_no_longer:
            return True

    return False


def _usable_until(filaments: Sequence[_Named], place: Place) -> datetime | None:
    """Until when one of the filaments may use this slot. None: the whole print."""
    moments = [
        None if one.only_from is None or place in one.places else one.only_from for one in filaments
    ]
    known = [moment for moment in moments if moment is not None]

    return max(known) if len(known) == len(moments) else None


def _during(
    began: datetime, until: datetime | None, stretch: PrintStretch, limit: datetime | None
) -> tuple[datetime, datetime | None] | None:
    """The part of this time that lies, or may lie, in the print, up to ``limit``."""
    start = began if stretch.began_at is None else max(began, stretch.began_at)
    ends = [moment for moment in (until, stretch.ended_by, limit) if moment is not None]
    end = min(ends, default=None)

    return None if end is not None and end <= start else (start, end)


def _unknown_after(here: Sequence[SlotInterval]) -> list[tuple[datetime, datetime | None]]:
    """When the slot became unknown, and until when. Several spools can be in an unknown place, so
    that place itself never becomes unknown."""
    if not here or here[0].slot_kind == SlotKind.UNKNOWN:
        return []

    nexts = [row.loaded_from for row in here[1:]]

    return [
        (row.loaded_until, following)
        for row, following in zip(here, [*nexts, None], strict=True)
        if row.loaded_until is not None and (following is None or following > row.loaded_until)
    ]


# --- One filament, as the rest of the module wants to hear about it -------------------------------


def _in_slot(
    use: PrintUse,
    named: Sequence[_Named],
    news: _News | None,
    stretch: PrintStretch,
    slots: Sequence[SlotInterval],
    stock: Collection[Spool],
) -> Filament:
    """``named``: the filaments whose spool belongs in this slot; ``use`` is the first of them."""
    place = named[0].place if named else (use.slot_kind, use.channel)
    assert place is not None and place[0] is not None  # noqa: S101 - by the caller
    in_slot = replace(use, slot_kind=place[0], channel=place[1], chosen_spool_id=None)
    spools: dict[UUID, SpoolInPrint] = {}

    for one in named:
        spool_id = one.use.chosen_spool_id
        assert spool_id is not None  # noqa: S101 - by the caller

        if one.joined is not None:
            spools[spool_id] = _joined(one.joined, spool_id, in_slot, stretch, slots)
            continue

        as_named_use = replace(use, chosen_spool_id=spool_id)
        [as_named] = certain_spools(as_named_use, stretch, (), stock).spools
        left_at = next(
            left_during(row, stretch)
            for row in _rows(slots)
            if row.spool_id == spool_id and _place(row) == place and _is_at_start(row, stretch)
        )
        spools[spool_id] = replace(
            as_named,
            use=in_slot,
            estimate_g=as_named.estimate_g if len(named) == 1 else None,
            in_slot_until=left_at,
        )

    for row in news.rows if news else ():
        assert row.spool_id is not None  # noqa: S101 - only these are news

        if row.spool_id not in spools:
            spools[row.spool_id] = _joined(row, row.spool_id, in_slot, stretch, slots)

    gaps = news.gaps if news else ()

    return in_slot, UseOfSpools(
        tuple(spools.values()),
        has_gap=bool(gaps),
        gap_began_at=gaps[0] if gaps else None,
        has_gap_since=bool(gaps),
    )


def _joined(
    row: SlotInterval,
    spool_id: UUID,
    in_slot: PrintUse,
    stretch: PrintStretch,
    slots: Sequence[SlotInterval],
) -> SpoolInPrint:
    began_at = stretch.began_at
    went_in_during = began_at is None or row.loaded_from > began_at
    left_at = left_during(row, stretch)
    came_back_from = row.came_back_from
    came_back_during = came_back_from is not None and (
        stretch.ended_by is None or came_back_from < stretch.ended_by
    )

    return SpoolInPrint(
        spool_id,
        in_slot,
        is_certain=True,
        began_at=_earliest_start(row, stretch, slots) if went_in_during else began_at,
        joined_during=went_in_during or left_at is not None or came_back_during,
        in_slot_from=row.loaded_from if went_in_during else None,
        in_slot_until=left_at,
    )


def _earliest_start(
    row: SlotInterval, stretch: PrintStretch, slots: Sequence[SlotInterval]
) -> datetime | None:
    """The earliest moment at which this spool can have joined. None: that is unknown.

    Naming a spool in an unknown slot doesn't say when it went in, unless the owner gave the time.
    """
    ended = [
        other.loaded_until
        for other in slots
        if _place(other) == _place(row)
        and row.slot_kind != SlotKind.UNKNOWN
        and other.loaded_until is not None
        and other.loaded_until <= row.loaded_from
    ]
    unknown_since = max(
        (moment for moment in (*ended, stretch.began_at) if moment is not None), default=None
    )

    if row.has_entered_start or unknown_since == row.loaded_from:
        return row.loaded_from

    left_at = left_another_slot(row, slots)
    was_elsewhere = left_at is not None and (unknown_since is None or left_at > unknown_since)

    return left_at if was_elsewhere else unknown_since


def _common(uses: Sequence[PrintUse], place: Place) -> PrintUse:
    """Only what all of these filaments have in common is known about the one in this slot."""
    first = uses[0]
    has_one_material = len({use.material for use in uses}) == 1
    has_one_colour = len({(use.colour_name, use.colour_hex) for use in uses}) == 1

    return PrintUse(
        material=first.material if has_one_material else None,
        colour_name=first.colour_name if has_one_colour else None,
        colour_hex=first.colour_hex if has_one_colour else None,
        slot_kind=place[0],
        channel=place[1],
        known_when_named=first.known_when_named,
    )


def _is_at_start(row: SlotInterval, stretch: PrintStretch) -> bool:
    began_at = stretch.began_at

    return (
        began_at is not None
        and row.loaded_from <= began_at
        and (row.loaded_until is None or row.loaded_until > began_at)
    )


def _rows(slots: Sequence[SlotInterval]) -> list[SlotInterval]:
    return sorted(slots, key=lambda row: row.loaded_from)


def _place(row: SlotInterval) -> Place:
    return SlotKind(row.slot_kind), row.channel
