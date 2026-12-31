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

from filamentry.spools.administration import EntryKind
from filamentry.spools.books import SpoolBook, changes_by_hand, load_book, to_anchor
from filamentry.spools.free_filament_order import JudgedPrint, Order, judge
from filamentry.spools.free_filament_types import Change, PrintOnSpool
from filamentry.spools.history_contracts import HistoryKind, HistoryLine, NotCountedReason
from filamentry.spools.measuring import change_order, entry_order, order_against
from filamentry.spools.models import (
    LedgerEntry,
    SettlementLine,
    Spool,
    Tare,
    WeighIn,
)
from filamentry.spools.print_facts import SpoolReadings, with_answers
from filamentry.spools.spool_history_prints import (
    HistoryEvent,
    PrintEvent,
    open_prints,
    print_events,
)

_ZERO = Decimal(0)


def spool_history(
    session: Session, spool_id: UUID, *, limit: int, offset: int
) -> tuple[list[HistoryLine], int]:
    """One page, newest first, and the number of lines. Prints that wait stand on top."""
    book = load_book(session, spool_id)
    events = [
        *_weighing_events(session, book),
        *_events_by_hand(session, book.spool),
        *print_events(session, spool_id),
    ]
    lines = [*open_prints(book), *_with_balance(book, events)[::-1]]

    return lines[offset : offset + limit], len(lines)


# --- The running balance --------------------------------------------------------------------------


def _with_balance(book: SpoolBook, events: Sequence[HistoryEvent]) -> list[HistoryLine]:
    """Oldest first. What an earlier amount already contains changes nothing any more."""
    last: WeighIn | None = None
    left_g: Decimal | None = None
    # Prints that took an unknown part since the last amount, so what is left is "at most".
    unknown: set[UUID] = set()
    prints = _latest_by_print(events) | {
        on_spool.print_id: on_spool for on_spool in book.facts.prints
    }
    # By every record of it: a weighing can be about one that was merged since.
    open_now = {
        record_id: on_spool for on_spool in book.facts.prints for record_id in on_spool.record_ids
    }
    lines = []

    for event in sorted(events, key=lambda one: (one.at, *one.order)):
        change_g = event.line.change_g

        if event.reading is not None:
            counted_g = event.reading.net_g
            change_g = None if left_g is None or counted_g is None else counted_g - left_g
            left_g, last = counted_g, event.reading
            unknown = {
                print_id
                for print_id, on_spool in prints.items()
                if order_against(on_spool, last) is Order.AROUND_ANCHOR
            }
        elif event.change is not None:
            change_g = _effect_by_hand(event.change, last)
            left_g = None if left_g is None else left_g + change_g
        elif event.print is not None:
            change_g = _effect(event.print, last)
            left_g = None if left_g is None else left_g + change_g
            print_id = event.print.attempt.attempt_id
            now = _judged(event.print.after, last)

            if now.grams_unknown:
                # "Unknown" and not "No change", when nothing with a number came off.
                change_g = change_g or None

            if now.grams_unknown or now.unsplit_g > 0:
                unknown = unknown | {print_id}
            else:
                unknown = unknown - {print_id}
        elif event.unsure_about in open_now and _waits(open_now[event.unsure_about], last):
            unknown = unknown | {open_now[event.unsure_about].print_id}

        lines.append(
            replace(
                event.line,
                change_g=change_g,
                left_g=left_g,
                left_is_at_most=bool(unknown) and left_g is not None,
                already_weighed=_is_contained(event, last),
            )
        )

    return _ending_as_the_spool(lines, book)


def _ending_as_the_spool(lines: list[HistoryLine], book: SpoolBook) -> list[HistoryLine]:
    """The newest line says "at most" exactly when the spool does: a print without a line of its own
    can be the reason, such as one that this spool joined after a swap."""
    if not lines or lines[-1].left_g is None:
        return lines

    return [*lines[:-1], replace(lines[-1], left_is_at_most=book.free.is_upper_bound)]


def _latest_by_print(events: Sequence[HistoryEvent]) -> dict[UUID, PrintOnSpool]:
    """Every confirmed print of the spool, as it is confirmed now."""
    latest: dict[UUID, PrintOnSpool] = {}

    for event in sorted(events, key=lambda one: one.order):
        if event.print is not None:
            latest[event.print.attempt.attempt_id] = event.print.after

    return {print_id: after for print_id, after in latest.items() if after.used is not None}


def _effect_by_hand(change: Change, last: WeighIn | None) -> Decimal:
    is_contained = last is not None and change_order(change, last) is Order.BEFORE_ANCHOR

    return _ZERO if is_contained else change.grams


def _effect(event: PrintEvent, last: WeighIn | None) -> Decimal:
    """The change of what is left, as far as it is known."""
    return sum(
        (
            entry.grams
            for entry, line in event.entries
            if _order(entry, line, event, last) is Order.AFTER_ANCHOR
        ),
        _ZERO,
    )


def _order(
    entry: LedgerEntry, line: SettlementLine, event: PrintEvent, last: WeighIn | None
) -> Order:
    if last is None:
        return Order.AFTER_ANCHOR

    return entry_order(entry, line, event.attempt, last, event.spools.get(line.id))


def _waits(on_spool: PrintOnSpool, last: WeighIn | None) -> bool:
    judged = _judged(on_spool, last)

    return judged.is_unconfirmed and not judged.is_in_anchor


def _judged(on_spool: PrintOnSpool, last: WeighIn | None) -> JudgedPrint:
    if last is None:
        return judge(on_spool, None)

    return judge(with_answers(on_spool, SpoolReadings(last, ())), to_anchor(last))


def _is_contained(event: HistoryEvent, last: WeighIn | None) -> bool:
    if last is None:
        return False
    if event.change is not None:
        return change_order(event.change, last) is Order.BEFORE_ANCHOR
    if event.print is None:
        return False

    return bool(event.print.entries) and all(
        _order(entry, line, event.print, last) is Order.BEFORE_ANCHOR
        for entry, line in event.print.entries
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
        unsure_about=reading.during_attempt_id
        if not_counted is NotCountedReason.ORDER_UNKNOWN
        else None,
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
            stated_g=reading.stated_net_g,
            corrects_amount=reading.corrects_amount,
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

    net_g = reading.gross_g - by_then[-1].tare_g
    return net_g if net_g >= 0 else None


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


def _events_by_hand(session: Session, spool: Spool) -> list[HistoryEvent]:
    entries = session.scalars(
        select(LedgerEntry).where(
            LedgerEntry.spool_id == spool.id, LedgerEntry.kind != EntryKind.USAGE
        )
    ).all()
    events = []

    for entry, change in changes_by_hand(entries):
        # An undo stands when it was done, and counts from the moment of what it takes back.
        is_undo = entry.reverses_id is not None
        at = entry.created_at if is_undo else entry.occurred_at
        # Of a sample spool that is a moment of the recording, while the real time is shown.
        happened_at = entry.created_at if spool.simulated else at

        if is_undo:
            kind = HistoryKind.UNDONE
        else:
            is_disposal = entry.kind == EntryKind.DISPOSAL
            kind = HistoryKind.THREW_AWAY if is_disposal else HistoryKind.ADDED

        events.append(
            HistoryEvent(
                at=at,
                # Among the weighings of the same moment, by when it was saved.
                order=(1, entry.created_at, entry.id),
                change=change,
                line=HistoryLine(
                    id=entry.id,
                    kind=kind,
                    happened_at=happened_at,
                    change_g=None,
                    left_g=None,
                    used_g=abs(entry.grams),
                    note=entry.reason,
                ),
            )
        )

    return events
