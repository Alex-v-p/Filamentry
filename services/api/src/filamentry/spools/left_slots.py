"""The slots that a spool leaves, by a move or because it is used up: empty from that moment."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.spools import history
from filamentry.spools.contracts import SlotKind, SlotStart
from filamentry.spools.models import SlotInterval
from filamentry.spools.slot_history import EMPTIED_INTERVALS_FACT, ReplacedIntervals
from filamentry.spools.slot_reading import row_before


def emptied_with(session: Session, moved: SlotInterval) -> list[SlotInterval]:
    """The slots that became empty because this spool moved, as far as that still counts."""
    if moved.spool_id is None:
        return []

    entry = history.entry_of_slot_content(session, moved.spool_id, moved.id)

    if entry is None:
        return []

    # Entries from before moves emptied the other slot don't have this fact.
    row_ids = [UUID(row_id) for row_id in entry.facts.get(EMPTIED_INTERVALS_FACT, [])]
    rows = [session.get_one(SlotInterval, row_id) for row_id in row_ids]

    return [row for row in rows if row.voided_at is None and row.spool_id is None]


def left_for(
    session: Session, emptied: Sequence[SlotInterval], spool_id: UUID | None
) -> list[tuple[SlotInterval, SlotInterval]]:
    """Where the spool was until it moved, each with the row that made that slot empty."""
    found = [(row_before(session, empty), empty) for empty in emptied]

    return [(row, empty) for row, empty in found if row is not None and row.spool_id == spool_id]


def stay_since_same_moment(
    session: Session,
    spool_id: UUID,
    empty: SlotInterval,
    until: datetime,
    replaced: ReplacedIntervals,
) -> None:
    """The spool moved at the very moment that it went in, so its own row was voided. Now that it
    turns out to have moved later, it was in this slot until then."""
    if until <= empty.loaded_from:
        return

    was_there = session.scalar(
        select(SlotInterval)
        .where(
            SlotInterval.printer_id == empty.printer_id,
            SlotInterval.slot_kind == empty.slot_kind,
            SlotInterval.channel.is_not_distinct_from(empty.channel),
            SlotInterval.spool_id == spool_id,
            SlotInterval.loaded_from == empty.loaded_from,
        )
        .order_by(SlotInterval.id.desc())
        .limit(1)
    )

    if was_there is None:
        return

    stayed = SlotInterval(
        printer_id=empty.printer_id,
        slot_kind=empty.slot_kind,
        channel=empty.channel,
        spool_id=spool_id,
        loaded_from=empty.loaded_from,
        loaded_until=until,
        start_given=was_there.start_given,
    )
    session.add(stayed)
    session.flush()
    replaced.emptied.append(stayed.id)


def emptied_after(session: Session, row: SlotInterval) -> SlotInterval | None:
    """What says that the slot is empty since the spool of this row left it, also when voided."""
    return session.scalar(
        select(SlotInterval)
        .where(
            SlotInterval.id != row.id,
            SlotInterval.printer_id == row.printer_id,
            SlotInterval.slot_kind == row.slot_kind,
            SlotInterval.channel.is_not_distinct_from(row.channel),
            SlotInterval.spool_id.is_(None),
            SlotInterval.loaded_from == (row.loaded_until or row.loaded_from),
        )
        .order_by(SlotInterval.created_at.desc(), SlotInterval.id.desc())
        .limit(1)
    )


def leave_empty(
    session: Session,
    left: Sequence[SlotInterval],
    since: datetime,
    start_given: SlotStart,
    replaced: ReplacedIntervals,
) -> None:
    """Records that these slots are empty since then. ``left``: one row of each slot, voided or
    ended by now. A row that had an end keeps it, because something else went in the slot then.
    """
    for row in left:
        # Other spools can be in "some slot, unknown which", so nothing is known to be empty.
        if row.slot_kind == SlotKind.UNKNOWN:
            continue

        until = row.loaded_until if row.spool_id is None else None

        if until is not None and until <= since:
            continue

        empty = SlotInterval(
            printer_id=row.printer_id,
            slot_kind=row.slot_kind,
            channel=row.channel,
            spool_id=None,
            loaded_from=since,
            loaded_until=until,
            start_given=start_given,
        )
        session.add(empty)
        session.flush()
        replaced.emptied.append(empty.id)
