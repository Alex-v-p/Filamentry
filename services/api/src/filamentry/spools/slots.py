"""Which spool is in which slot, as the owner says it. Never derived from a printer report."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.spools.contracts import (
    AttemptToReview,
    SlotAssignment,
    SlotChange,
    SlotChangeResult,
    SlotKind,
)
from filamentry.spools.inputs import past_instant
from filamentry.spools.models import AttemptUsage, SettlementLine, SlotInterval, Spool
from filamentry.spools.stock import lock_spool, refuse_retired

# Slot changes are rare and touch several rows, so they simply run one after the other.
_SLOTS_LOCK = 7_302_051


def lock_slots(session: Session) -> None:
    """Take this before any spool lock."""
    session.execute(select(func.pg_advisory_xact_lock(_SLOTS_LOCK)))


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

    return [_assignment(row) for row in rows]


def assign_slot(session: Session, actor: Actor, change: SlotChange) -> SlotChangeResult:
    """Records what is in a slot since a moment, which may lie in the past.

    Everything recorded for the slot from that moment on is replaced, since the owner describes
    what is there now. With ``move``, so is everything recorded for the spool in other slots.
    Saying the same again changes nothing. Settled prints that were charged to a spool that was
    not in that slot after all are returned for review, never changed.
    """
    _check_slot(change.slot_kind, change.channel)

    if change.slot_kind is SlotKind.UNKNOWN and change.spool_id is None:
        raise InvalidInputError("An unknown slot cannot be empty. Choose the spool that is in it.")

    lock_slots(session)
    now = utc_now()
    since = past_instant(change.since, now)
    spool = None if change.spool_id is None else lock_spool(session, change.spool_id)

    if spool is not None:
        refuse_retired(spool)

    later_here = _intervals_from(session, change, since)
    current = next((row for row in later_here if row.loaded_until is None), None)

    if (
        current is not None
        and current.spool_id == change.spool_id
        and (change.since is None or current.loaded_from <= since)
    ):
        return SlotChangeResult(False, _assignment(current), ())

    elsewhere = [] if spool is None else _spool_intervals_from(session, spool.id, since)
    elsewhere = [row for row in elsewhere if row not in later_here]

    if spool is not None and elsewhere and not change.move:
        raise _in_other_slot(spool, elsewhere[-1])

    # The same spool in the same slot stays right. Read this before the intervals are ended.
    wrong_intervals = [row for row in later_here if row.spool_id != change.spool_id] + elsewhere
    attempts_to_review = _charged_during(session, wrong_intervals, since, change.channel)

    _end_intervals([*later_here, *elsewhere], since, now)
    session.flush()

    interval = SlotInterval(
        printer_id=change.printer_id,
        slot_kind=change.slot_kind,
        channel=change.channel,
        spool_id=change.spool_id,
        loaded_from=since,
    )
    session.add(interval)
    session.flush()

    content = "empty" if spool is None else spool.label
    _record_change(session, actor, "slot.assigned", change, spool, current, content, since)

    return SlotChangeResult(
        changed=True,
        assignment=_assignment(interval),
        attempts_to_review=attempts_to_review,
    )


def clear_slot(session: Session, actor: Actor, change: SlotChange) -> bool:
    """The owner no longer knows what is in the slot, or took the spool out of an unknown slot.

    ``change.spool_id`` is only used for an unknown slot. Returns False when nothing was recorded.
    """
    _check_slot(change.slot_kind, change.channel)

    if change.slot_kind is SlotKind.UNKNOWN and change.spool_id is None:
        raise InvalidInputError("Choose the spool that you took out.")

    lock_slots(session)
    now = utc_now()
    since = past_instant(change.since, now)
    rows = _intervals_from(session, change, since)

    if not rows:
        return False

    _end_intervals(rows, since, now)
    session.flush()
    _record_change(session, actor, "slot.cleared", change, None, rows[-1], "unknown", since)

    return True


def unload_spool(session: Session, spool_id: UUID, at: datetime) -> None:
    """The spool leaves the printer. Requires ``lock_slots``."""
    _end_intervals(_spool_intervals_from(session, spool_id, at), at, at)
    session.flush()


def _check_slot(kind: SlotKind, channel: int | None) -> None:
    if kind is SlotKind.FEEDER and (channel is None or channel < 1):
        raise InvalidInputError("Choose which feeder slot, starting at 1.")
    if kind is not SlotKind.FEEDER and channel is not None:
        raise InvalidInputError("Only feeder slots have a number.")


def _intervals_from(
    session: Session, change: SlotChange, since: datetime
) -> Sequence[SlotInterval]:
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
        .where(slot, _reaches(since))
        .order_by(SlotInterval.loaded_from)
        .execution_options(populate_existing=True)
    ).all()


def _spool_intervals_from(
    session: Session, spool_id: UUID, since: datetime
) -> Sequence[SlotInterval]:
    return session.scalars(
        select(SlotInterval)
        .where(SlotInterval.spool_id == spool_id, _reaches(since))
        .order_by(SlotInterval.loaded_from)
        .execution_options(populate_existing=True)
    ).all()


def _reaches(since: datetime) -> ColumnElement[bool]:
    return and_(
        SlotInterval.voided_at.is_(None),
        or_(SlotInterval.loaded_until.is_(None), SlotInterval.loaded_until > since),
    )


def _end_intervals(rows: Sequence[SlotInterval], since: datetime, now: datetime) -> None:
    for row in rows:
        if row.loaded_from >= since:
            row.voided_at = now
        else:
            row.loaded_until = since


def _charged_during(
    session: Session,
    intervals: Sequence[SlotInterval],
    since: datetime,
    new_channel: int | None,
) -> tuple[AttemptToReview, ...]:
    """Settled prints from after ``since`` that were charged as these wrong intervals say.

    They were charged to the spool of an interval, on its slot, and began before it left. When the
    interval itself began does not matter: slots are often recorded only after a print, and the
    owner's change contradicts such a print just the same.
    """
    # Without a known start, the print ran at least from the last moment it was seen printing.
    ran_from = func.coalesce(
        AttemptUsage.started_at, AttemptUsage.ended_after, AttemptUsage.effective_at
    )
    relies_on_interval = [
        and_(
            SettlementLine.spool_id == row.spool_id,
            _charged_on_slot(row, new_channel),
            AttemptUsage.effective_at > since,
            true() if row.loaded_until is None else ran_from < row.loaded_until,
        )
        for row in intervals
        if row.spool_id is not None
    ]

    if not relies_on_interval:
        return ()

    rows = session.execute(
        select(SettlementLine, AttemptUsage)
        .join(AttemptUsage, AttemptUsage.attempt_id == SettlementLine.attempt_id)
        .where(
            or_(*relies_on_interval),
            SettlementLine.superseded_by_id.is_(None),
            AttemptUsage.simulated.is_(False),
        )
        .order_by(AttemptUsage.effective_at, SettlementLine.id)
    )

    return tuple(
        AttemptToReview(line.attempt_id, attempt.settlement_number, line.spool_id, line.grams)
        for line, attempt in rows
        if line.spool_id is not None
    )


def _charged_on_slot(interval: SlotInterval, new_channel: int | None) -> ColumnElement[bool]:
    """Lines that may have used the slot of a wrong interval."""
    # In an unknown slot the spool may have fed any channel. Only the new one is right after all.
    if interval.slot_kind == SlotKind.UNKNOWN:
        on_wrong_channel = SettlementLine.channel.is_distinct_from(new_channel)
    else:
        on_wrong_channel = SettlementLine.channel == interval.channel

    # A line without a channel may have used any slot, so it is included.
    return or_(SettlementLine.channel.is_(None), on_wrong_channel)


def _in_other_slot(spool: Spool, interval: SlotInterval) -> ConflictError:
    place = _slot_name(SlotKind(interval.slot_kind), interval.channel)

    return ConflictError(
        f"{spool.label} is already in {place}. Move it, or choose another spool.",
        code="spool_in_other_slot",
        context={
            "printer_id": str(interval.printer_id),
            "slot_kind": interval.slot_kind,
            "channel": interval.channel,
        },
    )


def _slot_name(kind: SlotKind, channel: int | None) -> str:
    names = {
        SlotKind.FEEDER: f"slot {channel}",
        SlotKind.EXTERNAL: "the external holder",
        SlotKind.UNKNOWN: "an unknown slot",
    }

    return names[kind]


def _record_change(
    session: Session,
    actor: Actor,
    action: str,
    change: SlotChange,
    spool: Spool | None,
    previous: SlotInterval | None,
    content: str,
    since: datetime,
) -> None:
    previous_id = None if previous is None or previous.spool_id is None else previous.spool_id
    place = _slot_name(change.slot_kind, change.channel)
    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="printer",
            target_id=change.printer_id,
            summary=f"Set {place} to {content}.",
            changes={
                "spool_id": {
                    "from": None if previous_id is None else str(previous_id),
                    "to": None if spool is None else str(spool.id),
                },
                "since": {"from": None, "to": since.isoformat()},
            },
        ),
    )


def _assignment(row: SlotInterval) -> SlotAssignment:
    return SlotAssignment(
        id=row.id,
        printer_id=row.printer_id,
        slot_kind=SlotKind(row.slot_kind),
        channel=row.channel,
        spool_id=row.spool_id,
        loaded_from=row.loaded_from,
        loaded_until=row.loaded_until,
    )
