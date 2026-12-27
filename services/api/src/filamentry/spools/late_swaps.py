"""Whether the grams of a confirmed print can still move to the spool that was in its slot (H33.7).

The question can stand there for a while. Meanwhile the slot change can be undone or corrected, or
the spool can be used up; then moving the grams no longer applies (D4, "The situation changed while
the drawer was open").
"""

from collections.abc import Collection, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.spools.contracts import SlotKind
from filamentry.spools.models import AttemptUsage, SlotInterval, Spool
from filamentry.spools.print_contracts import UsageMove
from filamentry.spools.print_rows import PrintRows, load_prints, stretch_of, uses_of
from filamentry.spools.print_spools import overlaps
from filamentry.spools.reopened_prints import lock_prints
from filamentry.spools.slots import lock_slots


def moves_that_apply(session: Session, moves: Collection[UsageMove]) -> list[UsageMove]:
    """Those of which the slots still say that the print used the other spool. They stay so until
    the transaction ends. Requires that the prints themselves are held."""
    if not moves:
        return []

    lock_prints(session, {move.attempt_id for move in moves})
    lock_slots(session)
    rows = load_prints(session, [AttemptUsage.attempt_id.in_({move.attempt_id for move in moves})])

    return [move for move in moves if _applies(session, rows, move)]


def _applies(session: Session, rows: PrintRows, move: UsageMove) -> bool:
    spool = session.get(Spool, move.to_spool_id, populate_existing=True)

    if spool is None or spool.retired_at is not None:
        return False

    attempt = rows.attempts[move.attempt_id]
    stretch = stretch_of(attempt)
    start = attempt.started_at or attempt.first_seen_at or stretch.looked_from

    # Nobody knows the slots of a print that was never reported.
    if attempt.uses is None or start is None:
        return True

    in_print = [
        row
        for row in _slots_of(session, rows, attempt, move)
        if _may_be_used(attempt, row)
        and move.channel in (None, row.channel)
        and overlaps(row, start, stretch.ended_by)
    ]
    charged = [row for row in in_print if row.spool_id == move.from_spool_id]
    was_there_before = bool(charged)

    # Any slot will do for a line without one, so its own spool still being in the printer is what
    # says that the change was undone.
    if (
        move.channel is None
        and _is_logged(attempt)
        and any(row.loaded_from <= start and _stayed_until_the_end(row, attempt) for row in charged)
    ):
        return False

    return any(
        row.spool_id == move.to_spool_id
        and _stayed_until_the_end(row, attempt)
        and (row.loaded_from <= start or not was_there_before)
        for row in in_print
    )


def _slots_of(
    session: Session, rows: PrintRows, attempt: AttemptUsage, move: UsageMove
) -> Sequence[SlotInterval]:
    """A print that was logged while no printer was connected belongs to none, but slots can be
    filled in all the same. The two spools then say where they were: each is in one place at a
    time."""
    if attempt.printer_id is not None:
        return rows.slots_of(attempt)

    return session.scalars(
        select(SlotInterval)
        .where(
            SlotInterval.spool_id.in_((move.from_spool_id, move.to_spool_id)),
            SlotInterval.voided_at.is_(None),
        )
        .order_by(SlotInterval.loaded_from, SlotInterval.id)
        .execution_options(populate_existing=True)
    ).all()


def _is_logged(attempt: AttemptUsage) -> bool:
    """By hand: the owner named the spools, and no printer said from which slots."""
    return any(use.known_when_named is not None for use in uses_of(attempt))


def _may_be_used(attempt: AttemptUsage, row: SlotInterval) -> bool:
    """The owner logs a print without its slot."""
    uses = uses_of(attempt)
    places = {(use.slot_kind, use.channel) for use in uses}
    is_told = all(use.slot_kind is not None and use.known_when_named is None for use in uses)

    return not is_told or (SlotKind(row.slot_kind), row.channel) in places


def _stayed_until_the_end(row: SlotInterval, attempt: AttemptUsage) -> bool:
    ended_by = attempt.effective_at

    return row.loaded_until is None or (ended_by is not None and row.loaded_until >= ended_by)
