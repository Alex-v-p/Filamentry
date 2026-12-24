"""What went on and off one spool, line by line (H40).

The lines are worked out from the stored rows at every read, so they are right again after an undo
or a correction. They stand in the order things happened: a print when it ended, a weighing in its
place, and what was changed about them later when that was done.
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.spools.administration import EntryKind, WeighedWhen
from filamentry.spools.books import SpoolBook, load_book
from filamentry.spools.free_filament_order import Order
from filamentry.spools.history_contracts import HistoryKind, HistoryLine, NotCountedReason
from filamentry.spools.measuring import entry_order
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    RepeatedConfirmation,
    SettlementLine,
    SettlementRow,
    Tare,
    WeighIn,
)
from filamentry.spools.print_contracts import VoidReason
from filamentry.spools.print_facts import CONFIRMED_AMOUNTS

_ZERO = Decimal(0)


def spool_history(
    session: Session, spool_id: UUID, *, limit: int, offset: int
) -> tuple[list[HistoryLine], int]:
    """One page, newest first, and the number of lines. Prints that wait stand on top."""
    book = load_book(session, spool_id)
    events = [
        *_weighing_events(session, book),
        *_changes_by_hand(session, spool_id),
        *_print_events(session, spool_id),
    ]
    lines = [*_open_prints(book), *_with_balance(events)[::-1]]

    return lines[offset : offset + limit], len(lines)


# --- The running balance --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Event:
    """One line before its balance is known. A counted ``reading`` starts the balance again."""

    at: datetime
    line: HistoryLine
    # At the same moment a change stands before a weighing, which contains it.
    order: tuple[int, datetime, UUID]
    reading: WeighIn | None = None
    entries: Sequence[LedgerEntry] = ()
    attempt: AttemptUsage | None = None
    # A print of which some grams are unknown: what is left is "at most" from then on.
    leaves_unknown: bool = False


def _with_balance(events: Sequence[_Event]) -> list[HistoryLine]:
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


def _effect(event: _Event, last: WeighIn | None) -> tuple[Decimal | None, bool]:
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


def _order(entry: LedgerEntry, event: _Event, last: WeighIn | None) -> Order:
    return Order.AFTER_ANCHOR if last is None else entry_order(entry, event.attempt, last)


def _ended_after(event: _Event, last: WeighIn | None) -> bool:
    ended_at = None if event.attempt is None else event.attempt.effective_at

    return last is None or ended_at is None or ended_at > last.place_at


def _is_contained(event: _Event, last: WeighIn | None) -> bool:
    return bool(event.entries) and all(
        _order(entry, event, last) is Order.BEFORE_ANCHOR for entry in event.entries
    )


# --- Weighings and empty weights ------------------------------------------------------------------


def _weighing_events(session: Session, book: SpoolBook) -> list[_Event]:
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


def _weighing(reading: WeighIn, tares: Sequence[Tare], *, is_first: bool) -> _Event:
    not_counted = reading.why_not_counted

    if not_counted is not None:
        kind = HistoryKind.WEIGHED_NOT_COUNTED
    elif reading.corrects_amount:
        kind = HistoryKind.NUMBER_WAS_WRONG
    elif is_first:
        kind = HistoryKind.FIRST_AMOUNT
    else:
        kind = HistoryKind.WEIGHED if reading.gross_g is not None else HistoryKind.ROUGH_AMOUNT

    return _Event(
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


def _empty_weights(tares: Sequence[Tare], readings: Sequence[WeighIn]) -> list[_Event]:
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
                _Event(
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


def _changes_by_hand(session: Session, spool_id: UUID) -> list[_Event]:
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
            _Event(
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


# --- Prints ---------------------------------------------------------------------------------------


def _open_prints(book: SpoolBook) -> list[HistoryLine]:
    """Those that run or wait for their grams, the newest on top."""
    waiting = [
        on_spool for on_spool in book.facts.prints if on_spool.is_certain and on_spool.used is None
    ]
    waiting.sort(key=lambda one: (one.began_at is None, one.began_at), reverse=True)

    return [
        HistoryLine(
            id=on_spool.print_id,
            kind=HistoryKind.PRINT_OPEN,
            happened_at=on_spool.ended_by or on_spool.began_at,
            change_g=None,
            left_g=book.free.net_g,
            left_is_at_most=book.free.is_upper_bound,
            attempt_id=on_spool.print_id,
            print_label=on_spool.label,
        )
        for on_spool in waiting
    ]


@dataclass
class _PrintRows:
    attempt: AttemptUsage
    settlements: list[SettlementRow]
    lines: list[SettlementLine]
    entries: dict[UUID, list[LedgerEntry]]  # by the line they belong to, on this spool only


def _print_events(session: Session, spool_id: UUID) -> list[_Event]:
    prints = _load_prints(session, spool_id)
    events = [
        event
        for rows in prints.values()
        for settlement in rows.settlements
        if (event := _settlement_event(rows, settlement, spool_id)) is not None
    ]

    for repeat in session.scalars(
        select(RepeatedConfirmation).where(RepeatedConfirmation.attempt_id.in_(prints))
    ):
        attempt = prints[repeat.attempt_id].attempt
        events.append(
            _Event(
                at=repeat.created_at,
                order=(2, repeat.created_at, repeat.id),
                line=HistoryLine(
                    id=repeat.id,
                    kind=HistoryKind.ALREADY_RECORDED,
                    happened_at=repeat.created_at,
                    change_g=_ZERO,
                    left_g=None,
                    attempt_id=attempt.attempt_id,
                    print_label=attempt.label,
                ),
            )
        )

    return events


def _load_prints(session: Session, spool_id: UUID) -> dict[UUID, _PrintRows]:
    """Every print that was ever confirmed with this spool, with all its lines."""
    with_spool = select(SettlementLine.attempt_id).where(SettlementLine.spool_id == spool_id)
    prints = {
        attempt.attempt_id: _PrintRows(attempt, [], [], defaultdict(list))
        for attempt in session.scalars(
            select(AttemptUsage).where(AttemptUsage.attempt_id.in_(with_spool))
        )
    }

    for settlement in session.scalars(
        select(SettlementRow)
        .where(SettlementRow.attempt_id.in_(prints))
        .order_by(SettlementRow.number)
    ):
        prints[settlement.attempt_id].settlements.append(settlement)

    for line in session.scalars(
        select(SettlementLine)
        .where(SettlementLine.attempt_id.in_(prints))
        .order_by(SettlementLine.id)
    ):
        prints[line.attempt_id].lines.append(line)

    by_line = {line.id: line.attempt_id for rows in prints.values() for line in rows.lines}

    for entry in session.scalars(
        select(LedgerEntry)
        .where(LedgerEntry.spool_id == spool_id, LedgerEntry.settlement_line_id.in_(by_line))
        .order_by(LedgerEntry.id)
    ):
        assert entry.settlement_line_id is not None  # noqa: S101 - it was looked up by it
        attempt_id = by_line[entry.settlement_line_id]
        prints[attempt_id].entries[entry.settlement_line_id].append(entry)

    return prints


def _settlement_event(rows: _PrintRows, settlement: SettlementRow, spool_id: UUID) -> _Event | None:
    """What one confirmation, correction or taking back did to this spool. None: nothing."""
    added = [line for line in rows.lines if line.settlement_id == settlement.id]
    replaced = [line for line in rows.lines if line.superseded_by_id == settlement.id]
    new = [line for line in added if line.spool_id == spool_id]
    old = [line for line in replaced if line.spool_id == spool_id]

    if not new and not old:
        return None

    entries = [entry for line in old for entry in rows.entries[line.id] if entry.reverses_id]
    entries += [entry for line in new for entry in rows.entries[line.id] if not entry.reverses_id]
    kind = _kind_of(rows, settlement, old, new, replaced, added, spool_id)
    counting = [
        line
        for line in rows.lines
        if line.spool_id == spool_id and _counts_after(line, settlement, rows.settlements)
    ]
    is_original = kind is HistoryKind.PRINT
    at = rows.attempt.effective_at if is_original else settlement.created_at
    assert at is not None  # noqa: S101 - a confirmed print has a moment on which it counts
    of_lines = counting or old
    known = [line.grams for line in of_lines if line.grams is not None]

    return _Event(
        at=at,
        order=(0, settlement.created_at, settlement.id),
        entries=entries,
        attempt=rows.attempt,
        leaves_unknown=any(
            line.grams is None and line.after_weigh_in_g is None for line in counting
        ),
        line=HistoryLine(
            id=settlement.id,
            kind=kind,
            happened_at=at,
            change_g=None,
            left_g=None,
            used_g=sum(known, _ZERO) if len(known) == len(of_lines) else None,
            attempt_id=rows.attempt.attempt_id,
            print_label=rows.attempt.label,
            is_estimate=any(
                Provenance(line.provenance) not in CONFIRMED_AMOUNTS for line in of_lines
            ),
            waste_missing=any(line.waste_missing for line in of_lines),
            other_spool_id=_other_spool(spool_id, replaced, added, is_gone=bool(old))
            if kind is HistoryKind.PRINT_MOVED
            else None,
        ),
    )


def _counts_after(
    line: SettlementLine, settlement: SettlementRow, settlements: Sequence[SettlementRow]
) -> bool:
    numbers = {row.id: row.number for row in settlements}
    until = None if line.superseded_by_id is None else numbers[line.superseded_by_id]

    return numbers[line.settlement_id] <= settlement.number and (
        until is None or until > settlement.number
    )


def _kind_of(
    rows: _PrintRows,
    settlement: SettlementRow,
    old: Sequence[SettlementLine],
    new: Sequence[SettlementLine],
    replaced: Sequence[SettlementLine],
    added: Sequence[SettlementLine],
    spool_id: UUID,
) -> HistoryKind:
    if settlement.void_reason is not None:
        is_removal = settlement.void_reason == VoidReason.REMOVED

        return HistoryKind.PRINT_REMOVED if is_removal else HistoryKind.PRINT_TAKEN_BACK

    before = next((row for row in rows.settlements if row.number == settlement.number - 1), None)

    if before is not None and before.void_reason == VoidReason.REMOVED:
        return HistoryKind.PRINT_PUT_BACK
    if before is None or before.void_reason is not None:
        return HistoryKind.PRINT

    # It left this spool, or came to it, while another one gave or took it.
    other = _other_spool(spool_id, replaced, added, is_gone=bool(old))
    is_move = bool(old) != bool(new) and other is not None

    return HistoryKind.PRINT_MOVED if is_move else HistoryKind.PRINT_CORRECTED


def _other_spool(
    spool_id: UUID,
    replaced: Sequence[SettlementLine],
    added: Sequence[SettlementLine],
    *,
    is_gone: bool,
) -> UUID | None:
    others = {
        line.spool_id
        for line in (added if is_gone else replaced)
        if line.spool_id not in (None, spool_id)
    }

    return others.pop() if len(others) == 1 else None
