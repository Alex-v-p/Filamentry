"""What a settlement did, read back from the ledger."""

from dataclasses import replace
from uuid import UUID

from sqlalchemy import and_
from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.spools.attempts import active_lines
from filamentry.spools.books import SpoolBook, load_books
from filamentry.spools.contracts import LineEffect, SettledLine, SettlementResult
from filamentry.spools.free_filament_order import JudgedPrint, judge
from filamentry.spools.models import AttemptUsage, SettlementLine
from filamentry.spools.open_uses import open_gaps, open_uses
from filamentry.spools.print_rows import PrintRows, load_prints, open_or_unclear


def describe_settlement(session: Session, attempt_id: UUID, changed: bool) -> SettlementResult:
    """The settlement that counts now. ``changed`` tells whether this request made it.

    After everything was taken back there are no lines, and it isn't complete.
    """
    attempt = session.get_one(AttemptUsage, attempt_id)
    lines = active_lines(session, attempt_id)
    books = load_books(session, {line.spool_id for line in lines if line.spool_id is not None})

    return SettlementResult(
        number=attempt.settlement_number,
        changed=changed,
        complete=is_complete(session, attempt_id),
        lines=tuple(
            SettledLine(
                line_id=line.line_id,
                spool_id=line.spool_id,
                channel=line.channel,
                grams=line.grams,
                effect=_effect(line, books),
                net_g=None if line.spool_id is None else books[line.spool_id].free.net_g,
                provenance=Provenance(line.provenance),
                after_weigh_in_g=line.after_weigh_in_g,
                part_after_unknown=line.part_after_unknown,
                weigh_in_id=line.weigh_in_id,
                counted_at_log=line.counted_at_log,
            )
            for line in lines
        ),
    )


def is_complete(session: Session, attempt_id: UUID) -> bool:
    """Whether nothing about the filament of this print is open any more.

    A line without grams is settled once its spool was weighed after the print, so this can change
    without a new settlement. Nothing confirmed is never complete.
    """
    attempt = session.get_one(AttemptUsage, attempt_id)
    rows = load_prints(session, [AttemptUsage.attempt_id == attempt_id])

    return attempt.is_settled and not _still_open(session, rows)


def prints_with_open_lines(session: Session) -> set[UUID]:
    """Every confirmed print of which something about its filament is open, whatever opened it."""
    is_settled = and_(AttemptUsage.settlement_number > 0, AttemptUsage.is_voided.is_(False))

    return _still_open(session, load_prints(session, [and_(is_settled, open_or_unclear())]))


def _still_open(session: Session, rows: PrintRows) -> set[UUID]:
    """``rows``: of confirmed prints only."""
    found: set[UUID] = set()
    waiting: dict[UUID, set[UUID]] = {}

    for attempt_id, attempt in rows.attempts.items():
        lines = rows.lines.get(attempt_id, [])

        if any(line.spool_id is None and line.grams != 0 for line in lines) or open_gaps(
            rows, attempt
        ):
            found.add(attempt_id)
            continue

        waiting[attempt_id] = {
            line.spool_id for line in lines if line.grams is None and line.spool_id is not None
        }
        # Spools that turned out to have joined it.
        waiting[attempt_id] |= {
            use.spool.spool_id for use in open_uses(rows, attempt) if use.is_unknown_use
        }

    books = load_books(
        session, {spool_id for of_print in waiting.values() for spool_id in of_print}
    )

    for attempt_id, spool_ids in waiting.items():
        judged = [print_on(books[spool_id], attempt_id) for spool_id in spool_ids]

        if any(one is not None and one.grams_unknown for one in judged):
            found.add(attempt_id)

    return found


def print_on(book: SpoolBook, attempt_id: UUID) -> JudgedPrint | None:
    """The print compared with the last amount of the spool. None: that surely contains it."""
    return next(
        (
            judge(on_spool, book.facts.anchor)
            for on_spool in book.facts.prints
            if on_spool.print_id == attempt_id
        ),
        None,
    )


def _effect(line: SettlementLine, books: dict[UUID, SpoolBook]) -> LineEffect:
    if line.grams is None:
        return LineEffect.UNKNOWN_GRAMS
    if line.spool_id is None:
        return LineEffect.HISTORY_ONLY

    book = books[line.spool_id]
    judged = print_on(book, line.attempt_id)

    if judged is None:
        return LineEffect.ALREADY_WEIGHED

    of_line = [use for use in judged.on_spool.used or () if use.channel == line.channel]
    alone = judge(replace(judged.on_spool, used=tuple(of_line)), book.facts.anchor)

    if alone.unsplit_g > 0:
        return LineEffect.PART_UNKNOWN

    return LineEffect.DEDUCTED if alone.came_off else LineEffect.ALREADY_WEIGHED
