"""The slots that a spool leaves when it moves: known to be empty from that moment."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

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

    return [row for row in rows if row.voided_at is None]


def left_for(
    session: Session, emptied: Sequence[SlotInterval], spool_id: UUID | None
) -> list[tuple[SlotInterval, SlotInterval]]:
    """Where the spool was until it moved, each with the row that made that slot empty."""
    found = [(row_before(session, empty), empty) for empty in emptied]

    return [(row, empty) for row, empty in found if row is not None and row.spool_id == spool_id]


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
