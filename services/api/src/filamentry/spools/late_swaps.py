"""Whether the grams of a confirmed print can still move to the spool that was in its slot (H33.7).

The question can stand there for a while. Meanwhile the slot change can be undone or corrected, or
the spool can be used up; then moving the grams no longer applies (D4, "The situation changed while
the drawer was open").
"""

from collections.abc import Collection
from dataclasses import replace

from sqlalchemy.orm import Session

from filamentry.spools import history
from filamentry.spools.contracts import SlotKind
from filamentry.spools.logged_uses import Place
from filamentry.spools.models import AttemptUsage, SlotInterval, Spool
from filamentry.spools.print_contracts import UsageMove
from filamentry.spools.print_rows import (
    PrintRows,
    is_logged,
    load_prints,
    places_when_named,
    stretch_of,
    uses_of,
)
from filamentry.spools.print_spools import overlaps
from filamentry.spools.reopened_prints import lock_prints
from filamentry.spools.slots import lock_slots


def moves_that_apply(session: Session, moves: Collection[UsageMove]) -> list[UsageMove]:
    """Those of which the slots still say that the print used the other spool. They stay so until
    the transaction ends. Requires that the prints themselves are held.

    Of a print logged by hand they come back with the slot that a line without one belongs to
    (``UsageMove.named_in``).
    """
    if not moves:
        return []

    lock_prints(session, {move.attempt_id for move in moves})
    lock_slots(session)
    rows = load_prints(session, [AttemptUsage.attempt_id.in_({move.attempt_id for move in moves})])

    found = []

    for move in moves:
        attempt = rows.attempts[move.attempt_id]

        if move.channel is not None or not is_logged(attempt):
            place = None
        else:
            place = _place_of_line(rows, attempt, move)

            # Nothing says from which slot these grams came.
            if place is None:
                continue

        resolved = move if place is None else replace(move, named_in=place[1])
        if _still_current(session, rows, resolved) and _applies(session, rows, resolved, place):
            found.append(replace(resolved, settlement_number=attempt.settlement_number))

    return found


def _still_current(session: Session, rows: PrintRows, move: UsageMove) -> bool:
    """An earlier question survives only moves from other slots, on its original line.

    Resolve a logged line's slot first. Otherwise a move onto this spool could supply
    the very grams that a repeated answer would move back.
    """
    attempt = rows.attempts[move.attempt_id]
    source = [
        line
        for line in rows.lines.get(move.attempt_id, [])
        if move.between.takes(line.spool_id, line.channel)
    ]
    if not attempt.is_settled or not source:
        return False

    if move.settlement_number == attempt.settlement_number:
        return True

    channel = move.named_in or move.channel
    if channel is None or move.settlement_number > attempt.settlement_number:
        return False

    settlements = rows.settlements.get(move.attempt_id, [])
    numbers = {row.id: row.number for row in settlements}
    if move.settlement_number not in numbers.values() or any(
        numbers[line.settlement_id] > move.settlement_number for line in source
    ):
        return False

    for row in settlements:
        if row.number <= move.settlement_number:
            continue

        entry = history.entry_of_settlement(session, move.attempt_id, row.number)
        moved = entry.facts.get("moved_channels") if entry else None
        if not moved or None in moved or channel in moved:
            return False

    return True


def _place_of_line(rows: PrintRows, attempt: AttemptUsage, move: UsageMove) -> Place | None:
    """The slot that the line without one belongs to. None: nobody can tell."""
    places = places_when_named(attempt, move.from_spool_id)

    if len(places) != 1:
        return None

    [place] = places
    lines = [
        line
        for line in rows.lines[attempt.attempt_id]
        if line.spool_id in (move.from_spool_id, move.to_spool_id)
    ]

    # The place outside the feeder has no number to keep on the line. Beside another line of these
    # two spools, nobody could tell afterwards which grams came from there.
    return None if place[1] is None and len(lines) > 1 else place


def _applies(session: Session, rows: PrintRows, move: UsageMove, place: Place | None) -> bool:
    """``place``: of a line that has no slot itself, when it is known."""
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
        for row in rows.slots_of(attempt)
        if _may_be_used(attempt, row)
        and move.channel in (None, row.channel)
        and place in (None, (SlotKind(row.slot_kind), row.channel))
        and overlaps(row, start, stretch.ended_by)
    ]
    was_there_before = any(row.spool_id == move.from_spool_id for row in in_print)

    return any(
        row.spool_id == move.to_spool_id
        and _stayed_until_the_end(row, attempt)
        and (row.loaded_from <= start or not was_there_before)
        for row in in_print
    )


def _may_be_used(attempt: AttemptUsage, row: SlotInterval) -> bool:
    """The owner logs a print without its slot."""
    uses = uses_of(attempt)
    places = {(use.slot_kind, use.channel) for use in uses}
    is_told = all(use.slot_kind is not None and use.known_when_named is None for use in uses)

    return not is_told or (SlotKind(row.slot_kind), row.channel) in places


def _stayed_until_the_end(row: SlotInterval, attempt: AttemptUsage) -> bool:
    ended_by = attempt.effective_at

    return row.loaded_until is None or (ended_by is not None and row.loaded_until >= ended_by)
