"""What the owner said is in the slots, now and earlier."""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, or_, select, true
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from filamentry.spools.contracts import (
    OWN_SLOTS,
    SlotAssignment,
    SlotChange,
    SlotContent,
    SlotKind,
    SlotState,
    SlotStates,
)
from filamentry.spools.models import SlotInterval
from filamentry.spools.print_contracts import KnownContent


def slots_at(session: Session, printer_id: UUID, at: datetime) -> list[SlotAssignment]:
    """The manual slot mapping that was valid at an instant.

    A slot that is missing here is unknown: nobody has said what was in it.
    """
    rows = session.scalars(
        select(SlotInterval)
        .where(
            SlotInterval.printer_id == printer_id,
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_from <= at,
            or_(SlotInterval.loaded_until.is_(None), SlotInterval.loaded_until > at),
        )
        .order_by(SlotInterval.slot_kind, SlotInterval.channel, SlotInterval.id)
        .execution_options(populate_existing=True)
    )

    return [to_assignment(row) for row in rows]


def slots_during(
    session: Session, printer_id: UUID, start: datetime, end: datetime | None
) -> list[SlotAssignment]:
    """Everything that was in the slots between two moments, oldest first. ``end`` None: until now.

    A stretch that is missing here is unknown.
    """
    rows = session.scalars(
        select(SlotInterval)
        .where(
            SlotInterval.printer_id == printer_id,
            reaches(start),
            true() if end is None else SlotInterval.loaded_from < end,
        )
        .order_by(SlotInterval.loaded_from, SlotInterval.id)
        .execution_options(populate_existing=True)
    )

    return [to_assignment(row) for row in rows]


def contents_so_far(session: Session, printer_id: UUID | None) -> list[KnownContent]:
    """Everything that the owner has entered about the slots by now. Without a limit in time: what
    is said later about when a print ran, or what was in a slot, can reach back to any of it.
    ``printer_id`` None: the owner's own slots."""
    rows = slots_during(session, printer_id or OWN_SLOTS, datetime.min.replace(tzinfo=UTC), None)
    began = {(one.slot_kind, one.channel, one.loaded_from) for one in rows}
    found = {
        KnownContent(
            one.slot_kind, one.channel, one.spool_id, one.loaded_from, until=one.loaded_until
        )
        for one in rows
        if one.spool_id is not None
    }
    found |= {
        KnownContent(one.slot_kind, one.channel, None, one.loaded_until)
        for one in rows
        if one.loaded_until is not None
        and one.slot_kind is not SlotKind.UNKNOWN
        and (one.slot_kind, one.channel, one.loaded_until) not in began
    }

    return sorted(found, key=str)


def slot_states(
    session: Session, printer_id: UUID | None, channels: Sequence[int] = ()
) -> SlotStates:
    """What the owner said is in each place now. Unknown is never the same as empty.

    ``channels`` are the slots that are there for sure. A slot that the owner filled in is there
    too, whether or not the printer ever reported it. A spool that is in the printer in an unknown
    place stands behind the slots, as a place of the kind ``unknown``. ``printer_id`` None: the
    owner's own slots.
    """
    printer_id = printer_id or OWN_SLOTS
    rows = session.scalars(
        select(SlotInterval)
        .where(
            SlotInterval.printer_id == printer_id,
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_until.is_(None),
        )
        .order_by(SlotInterval.loaded_from, SlotInterval.id)
    ).all()
    known = {
        (SlotKind(row.slot_kind), row.channel): row
        for row in rows
        if row.slot_kind != SlotKind.UNKNOWN
    }

    unknown_since = _last_known_until(session, printer_id)

    def state(kind: SlotKind, channel: int | None) -> SlotState:
        place = (kind, channel)

        if place not in known:
            last = unknown_since.get(place)
            return SlotState(
                *place,
                SlotContent.UNKNOWN,
                since=last.loaded_until if last else None,
                since_unknown=last is not None and last.uncertain_end == last.loaded_until,
            )

        return _state(*place, known[place])

    filled_in = {
        channel for kind, channel in known if kind is SlotKind.FEEDER and channel is not None
    }
    in_unknown_place = [
        _state(SlotKind.UNKNOWN, None, row) for row in rows if row.slot_kind == SlotKind.UNKNOWN
    ]

    return SlotStates(
        printer_id=printer_id,
        slots=(
            *(state(SlotKind.FEEDER, channel) for channel in sorted({*channels, *filled_in})),
            *in_unknown_place,
        ),
        holder=state(SlotKind.EXTERNAL, None),
    )


def _last_known_until(
    session: Session, printer_id: UUID
) -> dict[tuple[SlotKind, int | None], SlotInterval]:
    """The most recent end for each slot, including how certain that time was."""
    rows = session.scalars(
        select(SlotInterval)
        .where(
            SlotInterval.printer_id == printer_id,
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_until.is_not(None),
        )
        .ext(distinct_on(SlotInterval.slot_kind, SlotInterval.channel))
        .order_by(SlotInterval.slot_kind, SlotInterval.channel, SlotInterval.loaded_until.desc())
    )
    return {(SlotKind(row.slot_kind), row.channel): row for row in rows}


def _state(kind: SlotKind, channel: int | None, row: SlotInterval) -> SlotState:
    since = (row.loaded_from, row.since_unknown)

    if row.spool_id is None:
        return SlotState(kind, channel, SlotContent.EMPTY, None, *since)

    return SlotState(kind, channel, SlotContent.SPOOL, row.spool_id, *since)


def row_before(session: Session, row: SlotInterval) -> SlotInterval | None:
    """What was in the slot until this went in. None: that was unknown.

    ``row`` can be voided: what was before it can have stayed longer than was said then.
    """
    if row.slot_kind == SlotKind.UNKNOWN:
        return None

    return session.scalar(
        select(SlotInterval).where(
            SlotInterval.printer_id == row.printer_id,
            SlotInterval.slot_kind == row.slot_kind,
            SlotInterval.channel.is_not_distinct_from(row.channel),
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_from < row.loaded_from,
            SlotInterval.loaded_until >= row.loaded_from,
        )
    )


def intervals_from(session: Session, change: SlotChange, since: datetime) -> Sequence[SlotInterval]:
    """What is recorded for this slot from ``since`` on, oldest first."""
    slot = and_(
        SlotInterval.printer_id == change.printer_id,
        SlotInterval.slot_kind == change.slot_kind,
        SlotInterval.channel.is_not_distinct_from(change.channel),
    )

    # Several spools can be in unknown slots of one printer; each has its own intervals.
    if change.slot_kind is SlotKind.UNKNOWN:
        slot = and_(slot, SlotInterval.spool_id == change.spool_id)

    return session.scalars(
        select(SlotInterval)
        .where(slot, reaches(since))
        .order_by(SlotInterval.loaded_from)
        .execution_options(populate_existing=True)
    ).all()


def spool_intervals_from(
    session: Session, spool_id: UUID, since: datetime
) -> Sequence[SlotInterval]:
    return session.scalars(
        select(SlotInterval)
        .where(SlotInterval.spool_id == spool_id, reaches(since))
        .order_by(SlotInterval.loaded_from)
        .execution_options(populate_existing=True)
    ).all()


def reaches(since: datetime) -> ColumnElement[bool]:
    """Intervals that were still going on after this moment."""
    return and_(
        SlotInterval.voided_at.is_(None),
        or_(SlotInterval.loaded_until.is_(None), SlotInterval.loaded_until > since),
    )


def to_assignment(row: SlotInterval) -> SlotAssignment:
    return SlotAssignment(
        id=row.id,
        printer_id=row.printer_id,
        slot_kind=SlotKind(row.slot_kind),
        channel=row.channel,
        spool_id=row.spool_id,
        loaded_from=row.loaded_from,
        loaded_until=row.loaded_until,
        since_unknown=row.since_unknown,
    )
