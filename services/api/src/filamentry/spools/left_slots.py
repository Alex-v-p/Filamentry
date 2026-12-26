"""The slots that a spool leaves, by a move or because it is used up: empty from that moment."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.spools import history
from filamentry.spools.contracts import SlotKind, SlotStart
from filamentry.spools.models import SlotInterval
from filamentry.spools.slot_history import (
    CAME_FROM_FACT,
    EMPTIED_INTERVALS_FACT,
    ReplacedIntervals,
)


@dataclass(frozen=True)
class LeftSlot:
    """The slot that a spool came from.

    ``row`` says that the spool was there; it is voided when the spool left at the very moment that
    it went in. ``empty`` says that nothing is there since, None when no time was left for that.
    ``next_change`` is when something else was said about the slot, None when that didn't happen.
    """

    row: SlotInterval
    empty: SlotInterval | None = None
    next_change: datetime | None = None


def just_left(rows: list[SlotInterval]) -> LeftSlot | None:
    """``rows``: where the spool is until now. Other spools can be in "some slot, unknown which",
    so that isn't known to be empty afterwards."""
    return next((LeftSlot(row) for row in rows if row.slot_kind != SlotKind.UNKNOWN), None)


def left_by(session: Session, moved: SlotInterval) -> LeftSlot | None:
    """Where the spool of this row was until it moved. None: in no other slot."""
    if moved.spool_id is None:
        return None

    entry = history.entry_of_slot_content(session, moved.spool_id, moved.id)

    # Entries from before moves emptied the other slot don't have these facts.
    if entry is None or entry.facts.get(CAME_FROM_FACT) is None:
        return None

    row = session.get_one(SlotInterval, UUID(entry.facts[CAME_FROM_FACT]))
    added = [
        session.get_one(SlotInterval, UUID(row_id))
        for row_id in entry.facts[EMPTIED_INTERVALS_FACT]
    ]
    empty = next((one for one in added if one.spool_id is None and one.voided_at is None), None)

    if empty is not None:
        return LeftSlot(row, empty, empty.loaded_until)

    return LeftSlot(row, None, row.loaded_until if row.voided_at is None else row.loaded_from)


def leave_at(
    session: Session,
    left: LeftSlot,
    since: datetime,
    start_given: SlotStart,
    replaced: ReplacedIntervals,
) -> None:
    """The spool was in the slot until ``since``, which is empty from then on. Both only as far as
    nothing else was said about the slot. Requires that ``left.empty`` is voided by now."""
    row = left.row
    stayed_until = since if left.next_change is None else min(since, left.next_change)

    if row.voided_at is None:
        replaced.stay_until(row, stayed_until)
    elif stayed_until > row.loaded_from:
        row = _add(session, row, row.spool_id, row.loaded_from, stayed_until, row.start_given)
        replaced.emptied.append(row.id)

    session.flush()
    replaced.came_from = row.id
    leave_empty(session, row, since, start_given, replaced, until=left.next_change)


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
    place: SlotInterval,
    since: datetime,
    start_given: SlotStart,
    replaced: ReplacedIntervals,
    *,
    until: datetime | None = None,
) -> None:
    """Records that the slot of this row is empty since then. ``until``: when something else was
    said about it."""
    if place.slot_kind == SlotKind.UNKNOWN or (until is not None and until <= since):
        return

    replaced.emptied.append(_add(session, place, None, since, until, start_given).id)


def _add(
    session: Session,
    place: SlotInterval,
    spool_id: UUID | None,
    since: datetime,
    until: datetime | None,
    start_given: str | None,
) -> SlotInterval:
    row = SlotInterval(
        printer_id=place.printer_id,
        slot_kind=place.slot_kind,
        channel=place.channel,
        spool_id=spool_id,
        loaded_from=since,
        loaded_until=until,
        start_given=start_given,
    )
    session.add(row)
    session.flush()

    return row
