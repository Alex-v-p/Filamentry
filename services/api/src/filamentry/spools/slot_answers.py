"""Slots that a printer no longer has, and colours that the owner says are right."""

from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.activity.sentences import change as value_change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.spools import history
from filamentry.spools.contracts import SlotAssignment, SlotColourAnswer, SlotKind
from filamentry.spools.history_format import into_slot, spool_item, who
from filamentry.spools.models import SlotColour, SlotInterval, Spool
from filamentry.spools.slot_history import ReplacedIntervals
from filamentry.spools.slot_reading import to_assignment
from filamentry.spools.slots import lock_slots
from filamentry.spools.stock import lock_spools_in_use
from filamentry.spools.stock_watch import StockWatch


def end_slots(
    session: Session, printer_id: UUID, keep: Collection[int], at: datetime
) -> list[SlotAssignment]:
    """The printer reports fewer slots: what was in the others left them at that moment.

    Returns what ended. ``keep`` are the channels that are still there; the spool holder always
    is. Repeating it changes nothing. Writes no history: D9 has no entry for it, and the slots of
    the spool show it.
    """
    lock_slots(session)
    lock_spools_in_use(session)
    gone = session.scalars(
        select(SlotInterval)
        .where(
            SlotInterval.printer_id == printer_id,
            SlotInterval.slot_kind == SlotKind.FEEDER,
            SlotInterval.channel.not_in(keep),
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_until.is_(None),
        )
        .order_by(SlotInterval.channel)
        .execution_options(populate_existing=True)
    ).all()

    if not gone:
        return []

    with StockWatch(session):
        ReplacedIntervals().end(gone, at, utc_now())

    return [to_assignment(row) for row in gone]


def keep_slot_spool(session: Session, actor: Actor, answer: SlotColourAnswer) -> bool:
    """ "White is right": no more note about this colour. False when that was already said.

    Raises ConflictError (``slot_changed``) when another spool is in the slot by now.
    """
    lock_slots(session)
    current = _spool_in_slot(session, answer.printer_id).get(_place(answer))

    if current != answer.spool_id:
        raise ConflictError("Another spool is in this slot by now.", code="slot_changed")

    row = session.get(SlotColour, (answer.printer_id, _place(answer)), with_for_update=True)

    if row is None:
        row = SlotColour(printer_id=answer.printer_id, place=_place(answer))
        session.add(row)
    elif (row.spool_id, row.reported_colour) == (answer.spool_id, answer.reported_colour):
        return False

    row.spool_id = answer.spool_id
    row.reported_colour = answer.reported_colour
    session.flush()
    _record_kept(session, actor, answer)

    return True


def _record_kept(session: Session, actor: Actor, answer: SlotColourAnswer) -> None:
    spool = session.get_one(Spool, answer.spool_id)
    slot = into_slot(answer.slot_kind, answer.channel)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action="slot.kept",
            target_type="printer",
            target_id=answer.printer_id,
            sentence=t"Kept {spool_item(spool)} {slot}",
            detail=f"The printer reported {answer.reported_colour.lower()} there.",
            items=(spool_item(spool, f"{who(actor)} kept it {slot}"),),
            changes={"reported_colour": value_change(None, answer.reported_colour)},
            facts={
                "slot_kind": answer.slot_kind.value,
                "channel": answer.channel,
                "place": _place(answer),
                "spool_id": str(answer.spool_id),
            },
            undo=history.while_unchanged(
                history.slot_content(answer.printer_id, answer.slot_kind, answer.channel)
            ),
        ),
    )


def slot_colour_answers(session: Session, printer_id: UUID) -> list[SlotColourAnswer]:
    """The answers that still count: those about the spool that is in the slot now.

    The caller compares the colour, because only it knows what the printer reports.
    """
    in_slot = _spool_in_slot(session, printer_id)
    rows = session.scalars(
        select(SlotColour).where(SlotColour.printer_id == printer_id).order_by(SlotColour.place)
    )

    return [
        SlotColourAnswer(printer_id, *_parsed(row.place), row.spool_id, row.reported_colour)
        for row in rows
        if in_slot.get(row.place) == row.spool_id
    ]


def _spool_in_slot(session: Session, printer_id: UUID) -> dict[str, UUID | None]:
    rows = session.scalars(
        select(SlotInterval).where(
            SlotInterval.printer_id == printer_id,
            SlotInterval.slot_kind != SlotKind.UNKNOWN,
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_until.is_(None),
        )
    )

    return {f"{row.slot_kind}:{row.channel or ''}": row.spool_id for row in rows}


def _place(answer: SlotColourAnswer) -> str:
    return f"{answer.slot_kind}:{answer.channel or ''}"


def _parsed(place: str) -> tuple[SlotKind, int | None]:
    kind, _, channel = place.partition(":")

    return SlotKind(kind), int(channel) if channel else None
