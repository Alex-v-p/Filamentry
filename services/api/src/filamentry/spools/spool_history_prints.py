"""The lines about prints in the history of one spool, before their balance is known."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.spools.books import SpoolBook
from filamentry.spools.free_filament_types import Change, PrintOnSpool
from filamentry.spools.history_contracts import HistoryKind, HistoryLine
from filamentry.spools.models import (
    AttemptUsage,
    LedgerEntry,
    RepeatedConfirmation,
    SettlementLine,
    SettlementRow,
    WeighIn,
)
from filamentry.spools.print_contracts import VoidReason
from filamentry.spools.print_facts import (
    CONFIRMED_AMOUNTS,
    earliest,
    spool_for_line,
    start_of_line,
    used_stretches,
)
from filamentry.spools.print_rows import later_parts, load_prints, merged_records
from filamentry.spools.print_spools import SpoolInPrint

_ZERO = Decimal(0)


@dataclass(frozen=True)
class HistoryEvent:
    """One line before its balance is known. A counted ``reading`` starts the balance again."""

    at: datetime
    line: HistoryLine
    # At the same moment a change stands before a weighing, which contains it.
    order: tuple[int, datetime, UUID]
    reading: WeighIn | None = None
    # Thrown away or added, or an undo of that.
    change: Change | None = None
    print: PrintEvent | None = None
    # A weighing that isn't counted, because the owner wasn't sure if this print had started.
    unsure_about: UUID | None = None


@dataclass(frozen=True)
class PrintEvent:
    """A confirmation of a print, or a change of it.

    ``entries`` are what it wrote on this spool. ``after`` is the print with all that is confirmed
    on this spool from then on, without use when that is nothing any more.
    """

    attempt: AttemptUsage
    entries: Sequence[tuple[LedgerEntry, SettlementLine]]
    after: PrintOnSpool
    spools: dict[UUID, SpoolInPrint]


def open_prints(book: SpoolBook) -> list[HistoryLine]:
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
    spools: dict[UUID, SpoolInPrint]


def print_events(session: Session, spool_id: UUID) -> list[HistoryEvent]:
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
            HistoryEvent(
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
        attempt.attempt_id: _PrintRows(attempt, [], [], defaultdict(list), {})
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

    current = load_prints(session, [AttemptUsage.attempt_id.in_(prints)])

    for item in prints.values():
        filaments = current.filaments_of(item.attempt)
        item.spools.update(
            (line.id, spool)
            for line in item.lines
            if line.spool_id == spool_id
            and (spool := spool_for_line(line, filaments, item.settlements)) is not None
        )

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


def _settlement_event(
    rows: _PrintRows, settlement: SettlementRow, spool_id: UUID
) -> HistoryEvent | None:
    """What one confirmation, correction or taking back did to this spool. None: nothing."""
    added = [line for line in rows.lines if line.settlement_id == settlement.id]
    replaced = [line for line in rows.lines if line.superseded_by_id == settlement.id]
    new = [line for line in added if line.spool_id == spool_id]
    old = [line for line in replaced if line.spool_id == spool_id]

    if not new and not old:
        return None

    entries = [
        (entry, line) for line in old for entry in rows.entries[line.id] if entry.reverses_id
    ]
    entries += [
        (entry, line) for line in new for entry in rows.entries[line.id] if not entry.reverses_id
    ]
    kind = _kind_of(rows, settlement, old, new, replaced, added, spool_id)
    counting = [
        line
        for line in rows.lines
        if line.spool_id == spool_id and _counts_after(line, settlement, rows.settlements)
    ]
    # Grams that came from another spool came off this one when it printed, not at the move.
    is_first_here = kind is HistoryKind.PRINT or (
        kind is HistoryKind.PRINT_MOVED and _is_first_on_spool(rows, settlement, spool_id)
    )
    at = rows.attempt.effective_at if is_first_here else settlement.created_at
    assert at is not None  # noqa: S101 - a confirmed print has a moment on which it counts
    of_lines = counting or old
    known = [line.grams for line in of_lines if line.grams is not None]

    return HistoryEvent(
        at=at,
        order=(0, settlement.created_at, settlement.id),
        print=PrintEvent(rows.attempt, entries, _confirmed_on_spool(rows, counting), rows.spools),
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


def _confirmed_on_spool(rows: _PrintRows, lines: Sequence[SettlementLine]) -> PrintOnSpool:
    attempt = rows.attempt
    used = tuple(
        stretch
        for line in lines
        for stretch in used_stretches(
            line,
            [entry for entry in rows.entries[line.id] if not entry.reverses_id],
            attempt.effective_at,
            spool=rows.spools.get(line.id),
        )
    )

    return PrintOnSpool(
        print_id=attempt.attempt_id,
        label=attempt.label,
        merged_ids=merged_records(attempt),
        later_part_ids=later_parts(attempt),
        began_at=earliest(start_of_line(line, rows.spools.get(line.id)) for line in lines)
        if lines
        else attempt.started_at,
        seen_running_until=attempt.ended_after,
        ended_by=attempt.effective_at,
        used=used or None,
    )


def _counts_after(
    line: SettlementLine, settlement: SettlementRow, settlements: Sequence[SettlementRow]
) -> bool:
    numbers = {row.id: row.number for row in settlements}
    until = None if line.superseded_by_id is None else numbers[line.superseded_by_id]

    return numbers[line.settlement_id] <= settlement.number and (
        until is None or until > settlement.number
    )


def _is_first_on_spool(rows: _PrintRows, settlement: SettlementRow, spool_id: UUID) -> bool:
    numbers = {row.id: row.number for row in rows.settlements}

    return all(
        numbers[line.settlement_id] >= settlement.number
        for line in rows.lines
        if line.spool_id == spool_id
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
