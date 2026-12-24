"""What went on and off one spool, line by line (H40).

The lines are worked out from the stored rows at every read, so they are right again after an undo
or a correction. They stand in the order things happened: a print when it ended, a weighing in its
place, and what was changed about them later when that was done.
"""

from collections.abc import Sequence
from dataclasses import replace
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.spools.administration import EntryKind, WeighedWhen
from filamentry.spools.books import SpoolBook, load_book
from filamentry.spools.free_filament_order import Order
from filamentry.spools.history_contracts import HistoryKind, HistoryLine, NotCountedReason
from filamentry.spools.measuring import entry_order
from filamentry.spools.models import (
    LedgerEntry,
    Tare,
    WeighIn,
)
from filamentry.spools.spool_history_prints import HistoryEvent, open_prints, print_events

_ZERO = Decimal(0)


def spool_history(
    session: Session, spool_id: UUID, *, limit: int, offset: int
) -> tuple[list[HistoryLine], int]:
    """One page, newest first, and the number of lines. Prints that wait stand on top."""
    book = load_book(session, spool_id)
    events = [
        *_weighing_events(session, book),
        *_changes_by_hand(session, spool_id),
        *print_events(session, spool_id),
    ]
    lines = [*open_prints(book), *_with_balance(events)[::-1]]

    return lines[offset : offset + limit], len(lines)


# --- The running balance --------------------------------------------------------------------------


def _with_balance(events: Sequence[HistoryEvent]) -> list[HistoryLine]:
    """Oldest first. What an earlier amount already contains changes nothing any more."""
    last: WeighIn | None = None
    left_g: Decimal | None = None
    unknown: set[UUID] = set()
    lines = []

    for event in sorted(events, key=lambda one: (one.at, *one.order)):
        change_g = event.line.change_g

        if event.reading is not None:
            counted_g = event.reading.net_g
            change_g = None if left_g is None or counted_g is None else counted_g - left_g
            left_g, last = counted_g, event.reading
            unknown = _weighed_during(event.reading)
        elif event.attempt is not None or event.entries:
            change_g, is_unclear = _effect(event, last)
            left_g = None if left_g is None else left_g + (change_g or _ZERO)

            if event.attempt is not None:
                print_id = event.attempt.attempt_id
                unknown = unknown | {print_id} if is_unclear else unknown - {print_id}

        lines.append(
            replace(
                event.line,
                change_g=change_g,
                left_g=left_g,
                left_is_at_most=bool(unknown) and left_g is not None,
                already_weighed=_is_contained(event, last),
            )
        )

    return lines


def _weighed_during(reading: WeighIn) -> set[UUID]:
    if reading.relation == WeighedWhen.AFTER_START and reading.during_attempt_id is not None:
        return {reading.during_attempt_id}

    return set()


def _effect(event: HistoryEvent, last: WeighIn | None) -> tuple[Decimal | None, bool]:
    """The change of what is left, and whether a part of it stays unknown."""
    orders = [_order(entry, event, last) for entry in event.entries]
    change_g = sum(
        (
            entry.grams
            for entry, order in zip(event.entries, orders, strict=True)
            if order is Order.AFTER_ANCHOR
        ),
        _ZERO,
    )
    is_unsplit = Order.AROUND_ANCHOR in orders and _net(event.entries) != 0

    if event.leaves_unknown:
        is_open = _ended_after(event, last)

        return (change_g or None if is_open else change_g), is_open

    return change_g, is_unsplit


def _net(entries: Sequence[LedgerEntry]) -> Decimal:
    return sum((entry.grams for entry in entries if entry.reverses_id is None), _ZERO)


def _order(entry: LedgerEntry, event: HistoryEvent, last: WeighIn | None) -> Order:
    return Order.AFTER_ANCHOR if last is None else entry_order(entry, event.attempt, last)


def _ended_after(event: HistoryEvent, last: WeighIn | None) -> bool:
    ended_at = None if event.attempt is None else event.attempt.effective_at

    return last is None or ended_at is None or ended_at > last.place_at


def _is_contained(event: HistoryEvent, last: WeighIn | None) -> bool:
    return bool(event.entries) and all(
        _order(entry, event, last) is Order.BEFORE_ANCHOR for entry in event.entries
    )


# --- Weighings and empty weights ------------------------------------------------------------------


def _weighing_events(session: Session, book: SpoolBook) -> list[HistoryEvent]:
    readings = session.scalars(
        select(WeighIn).where(WeighIn.spool_id == book.spool.id).order_by(WeighIn.id)
    ).all()
    tares = session.scalars(
        select(Tare).where(Tare.spool_id == book.spool.id).order_by(Tare.number)
    ).all()
    first = min(
        (one for one in readings if one.why_not_counted is None),
        key=lambda one: (one.place_at, one.created_at),
        default=None,
    )

    return [
        *(_weighing(reading, tares, is_first=reading is first) for reading in readings),
        *_empty_weights(tares, readings),
    ]


def _weighing(reading: WeighIn, tares: Sequence[Tare], *, is_first: bool) -> HistoryEvent:
    not_counted = reading.why_not_counted

    if not_counted is not None:
        kind = HistoryKind.WEIGHED_NOT_COUNTED
    elif reading.corrects_amount:
        kind = HistoryKind.NUMBER_WAS_WRONG
    elif is_first:
        kind = HistoryKind.FIRST_AMOUNT
    else:
        kind = HistoryKind.WEIGHED if reading.gross_g is not None else HistoryKind.ROUGH_AMOUNT

    return HistoryEvent(
        at=reading.place_at,
        reading=reading if not_counted is None else None,
        order=(1, reading.created_at, reading.id),
        line=HistoryLine(
            id=reading.id,
            kind=kind,
            happened_at=reading.measured_at,
            change_g=None,
            left_g=None,
            gross_g=reading.gross_g,
            tare_g=None if reading.tare is None else reading.tare.tare_g,
            tare_is_guess=reading.tare is not None and reading.tare.is_guess,
            previous_net_g=_net_when_saved(reading, tares),
            not_counted=not_counted,
            during_attempt_id=reading.during_attempt_id,
            note=reading.note,
        ),
    )


def _net_when_saved(reading: WeighIn, tares: Sequence[Tare]) -> Decimal | None:
    """ "was 192 g": what it said by the empty weight of that time, when that was another one."""
    if reading.gross_g is None or reading.tare is None:
        return None

    by_then = [tare for tare in tares if tare.created_at <= reading.created_at]

    if not by_then or by_then[-1].tare_g == reading.tare.tare_g:
        return None

    return reading.gross_g - by_then[-1].tare_g


def _empty_weights(tares: Sequence[Tare], readings: Sequence[WeighIn]) -> list[HistoryEvent]:
    """Always "No change": the weighings are already worked out again."""
    events = []
    previous: Tare | None = None

    for tare in tares:
        # The first one belongs to the spool as it was added, unless a weighing waited for it.
        waited = any(
            reading.gross_g is not None and reading.created_at < tare.created_at
            for reading in readings
        )

        if previous is not None or waited:
            events.append(
                HistoryEvent(
                    at=tare.created_at,
                    order=(2, tare.created_at, tare.id),
                    line=HistoryLine(
                        id=tare.id,
                        kind=HistoryKind.EMPTY_WEIGHT_CHANGED,
                        happened_at=tare.created_at,
                        change_g=_ZERO,
                        left_g=None,
                        tare_g=tare.tare_g,
                        tare_is_guess=tare.is_guess,
                        previous_tare_g=None if previous is None else previous.tare_g,
                        not_counted=None if tare.undone_at is None else NotCountedReason.UNDONE,
                        note=tare.reason,
                    ),
                )
            )

        if tare.undone_at is None:
            previous = tare

    return events


# --- Thrown away and added ------------------------------------------------------------------------


def _changes_by_hand(session: Session, spool_id: UUID) -> list[HistoryEvent]:
    entries = session.scalars(
        select(LedgerEntry).where(
            LedgerEntry.spool_id == spool_id, LedgerEntry.kind != EntryKind.USAGE
        )
    )
    events = []

    for entry in entries:
        # An undo stands when it was done, and counts from the moment of what it takes back.
        is_undo = entry.reverses_id is not None
        at = entry.created_at if is_undo else entry.occurred_at

        if is_undo:
            kind = HistoryKind.UNDONE
        else:
            is_disposal = entry.kind == EntryKind.DISPOSAL
            kind = HistoryKind.THREW_AWAY if is_disposal else HistoryKind.ADDED

        events.append(
            HistoryEvent(
                at=at,
                order=(0, entry.created_at, entry.id),
                entries=(entry,),
                line=HistoryLine(
                    id=entry.id,
                    kind=kind,
                    happened_at=at,
                    change_g=None,
                    left_g=None,
                    used_g=abs(entry.grams),
                    note=entry.reason,
                ),
            )
        )

    return events
