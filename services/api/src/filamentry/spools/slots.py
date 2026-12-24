"""Which spool is in which slot, as the owner says it. Never derived from a printer report."""

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityEvent, Actor, LinkedItem, Wording
from filamentry.activity.sentences import change as value_change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.spools import contracts, history, history_text
from filamentry.spools.contracts import (
    AttemptToReview,
    SlotAssignment,
    SlotChange,
    SlotChangeResult,
    SlotColourAnswer,
    SlotKind,
    SlotState,
    SlotStates,
)
from filamentry.spools.history_format import slot_name, spool_item
from filamentry.spools.history_text import SlotContent, SlotMove
from filamentry.spools.inputs import past_instant
from filamentry.spools.models import AttemptUsage, SettlementLine, SlotInterval, Spool
from filamentry.spools.stock import lock_spool, refuse_retired

# Slot changes are rare and touch several rows, so they simply run one after the other.
_SLOTS_LOCK = 7_302_051

# ASSUMPTION(holder-without-printer): the spool holder also exists without a printer (D4). What is
# on it then stands under this ID, because every place belongs to a printer.
NO_PRINTER = UUID(int=0)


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
            _reaches(start),
            true() if end is None else SlotInterval.loaded_from < end,
        )
        .order_by(SlotInterval.loaded_from, SlotInterval.id)
        .execution_options(populate_existing=True)
    )

    return [_assignment(row) for row in rows]


def slot_states(
    session: Session, printer_id: UUID | None, channels: Sequence[int] = ()
) -> SlotStates:
    """What the owner said is in each place now. Unknown is never the same as empty.

    ``channels`` are the slots that the printer last reported. A slot that the owner filled in is
    there too, whether or not the printer ever reported it. A spool that is in the printer in an
    unknown place stands behind the slots, as a place of the kind ``unknown``. ``printer_id`` None:
    no printer is connected.
    """
    printer_id = printer_id or NO_PRINTER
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

    def state(kind: SlotKind, channel: int | None) -> SlotState:
        return _state(kind, channel, known.get((kind, channel)))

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


def _state(kind: SlotKind, channel: int | None, row: SlotInterval | None) -> SlotState:
    if row is None:
        return SlotState(kind, channel, contracts.SlotContent.UNKNOWN)

    if row.spool_id is None:
        return SlotState(kind, channel, contracts.SlotContent.EMPTY)

    return SlotState(kind, channel, contracts.SlotContent.SPOOL, row.spool_id)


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

    # The same content in the slot, recorded as being there since another moment.
    is_new_start = current is not None and current.spool_id == change.spool_id

    if not is_new_start:
        _refuse_moved_print(change)

    elsewhere = [] if spool is None else _spool_intervals_from(session, spool.id, since)
    elsewhere = [row for row in elsewhere if row not in later_here]

    if spool is not None and elsewhere and not change.move:
        raise _in_other_slot(spool, elsewhere[-1])

    # The same spool in the same slot stays right. Read this before the intervals are ended.
    wrong_intervals = [row for row in later_here if row.spool_id != change.spool_id] + elsewhere
    attempts_to_review = _charged_during(session, wrong_intervals, since, change.channel)

    open_elsewhere = {row.id for row in elsewhere if row.loaded_until is None}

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

    called = _spools_in(session, [*later_here, *elsewhere, interval])
    before = _content(current, called)
    move = SlotMove(
        kind=change.slot_kind,
        channel=change.channel,
        before=before,
        after=_content(interval, called),
        since=since,
        left_slots=[
            (SlotKind(row.slot_kind), row.channel) for row in elsewhere if row.id in open_elsewhere
        ],
    )

    facts = {}
    also_needs = []
    others: tuple[LinkedItem, ...] = ()

    if is_new_start:
        words = history_text.slot_start_changed(actor, move, change.moves_print)

        if change.moves_print is not None:
            facts["moved_attempt_id"] = str(change.moves_print.id)
            # Undoing takes the move back too, which a newer correction of the print forbids.
            also_needs.append(history.usage(change.moves_print.id))
    else:
        words = history_text.slot_changed(actor, move)
        others = _running_print(change)

    _record_change(
        session,
        actor,
        "slot.assigned",
        change,
        move,
        sentence=words.sentence,
        detail=words.detail,
        items=(*_with_others(words.items, called), *others),
        moved=[one for one in (before.spool, spool) if one is not None],
        left=elsewhere,
        facts=facts,
        also_needs=also_needs,
    )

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

    _refuse_moved_print(change)
    lock_slots(session)
    now = utc_now()
    since = past_instant(change.since, now)
    rows = _intervals_from(session, change, since)

    if not rows:
        return False

    called = _spools_in(session, rows)
    before = _content(rows[-1], called)

    # A spool that had left this slot already may be in another one now.
    was_in_it = rows[-1].loaded_until is None
    move = SlotMove(
        kind=change.slot_kind,
        channel=change.channel,
        before=before,
        after=SlotContent(known=False),
        since=since,
    )

    _end_intervals(rows, since, now)
    session.flush()

    words = history_text.slot_changed(actor, move)
    _record_change(
        session,
        actor,
        "slot.cleared",
        change,
        move,
        sentence=words.sentence,
        detail=words.detail,
        items=(*_with_others(words.items, called), *_running_print(change)),
        moved=[before.spool] if before.spool is not None and was_in_it else [],
    )

    return True


def end_slots(
    session: Session, printer_id: UUID, keep: Collection[int], at: datetime
) -> list[SlotAssignment]:
    """The printer reports fewer slots: what was in the others left them at that moment.

    Returns what ended. ``keep`` are the channels that are still there; the spool holder always
    is. Repeating it changes nothing. Writes no history: the page of the printer says it.
    """
    raise NotImplementedError


def keep_slot_spool(session: Session, actor: Actor, answer: SlotColourAnswer) -> bool:
    """ "White is right". False when that was already said."""
    raise NotImplementedError


def slot_colour_answers(session: Session, printer_id: UUID) -> list[SlotColourAnswer]:
    """The answers that still count for the spools now in the slots of this printer."""
    raise NotImplementedError


def unload_spool(session: Session, spool_id: UUID, at: datetime) -> Sequence[SlotInterval]:
    """The spool leaves the printer. Requires ``lock_slots``. Returns where it was."""
    rows = _spool_intervals_from(session, spool_id, at)
    _end_intervals(rows, at, at)
    session.flush()

    return rows


def _check_slot(kind: SlotKind, channel: int | None) -> None:
    if kind is SlotKind.FEEDER and (channel is None or channel < 1):
        raise InvalidInputError("Choose which feeder slot, starting at 1.")
    if kind is not SlotKind.FEEDER and channel is not None:
        raise InvalidInputError("Only feeder slots have a number.")


def _refuse_moved_print(change: SlotChange) -> None:
    if change.moves_print is not None:
        raise InvalidInputError(
            "A print only moves along when the time changes for what is already in the slot."
        )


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
    place = slot_name(SlotKind(interval.slot_kind), interval.channel)

    return ConflictError(
        f"{spool.label} is already in {place}. Move it, or choose another spool.",
        code="spool_in_other_slot",
        context={
            "printer_id": str(interval.printer_id),
            "slot_kind": interval.slot_kind,
            "channel": interval.channel,
        },
    )


# --- History --------------------------------------------------------------------------------------


def _spools_in(session: Session, rows: Sequence[SlotInterval]) -> dict[UUID, Spool]:
    wanted = {row.spool_id for row in rows if row.spool_id is not None}

    return {spool.id: spool for spool in session.scalars(select(Spool).where(Spool.id.in_(wanted)))}


def _content(row: SlotInterval | None, spools: Mapping[UUID, Spool]) -> SlotContent:
    if row is None:
        return SlotContent(known=False)

    spool = None if row.spool_id is None else spools[row.spool_id]

    return SlotContent(known=True, spool=spool, since=row.loaded_from)


def _running_print(change: SlotChange) -> tuple[LinkedItem, ...]:
    return () if change.running_print is None else (change.running_print,)


def _with_others(
    items: tuple[LinkedItem, ...], spools: Mapping[UUID, Spool]
) -> tuple[LinkedItem, ...]:
    """Also the spools that were recorded here for a time that now belongs to another one."""
    named = {item.id for item in items}

    return (*items, *(spool_item(spool) for spool in spools.values() if spool.id not in named))


def _record_change(
    session: Session,
    actor: Actor,
    action: str,
    change: SlotChange,
    move: SlotMove,
    *,
    sentence: Wording,
    detail: Wording | None,
    items: tuple[LinkedItem, ...],
    moved: Sequence[Spool],
    left: Sequence[SlotInterval] = (),
    facts: Mapping[str, str] | None = None,
    also_needs: Sequence[str] = (),
) -> None:
    """``moved``: the spools that are in another place now. ``left``: what was recorded for the
    spool in other slots. ``also_needs``: values that only the undo depends on."""
    before, after = move.before.spool, move.after.spool
    slot = history.slot_content(change.printer_id, change.slot_kind, change.channel)
    left_slots = [
        history.slot_content(row.printer_id, SlotKind(row.slot_kind), row.channel) for row in left
    ]
    places = [history.place(spool.id) for spool in moved]

    # Several spools can be in an unknown slot, so only the place of the spool itself counts there.
    values = [*left_slots, *places]
    if change.slot_kind is not SlotKind.UNKNOWN:
        values.append(slot)

    activity.record(
        session,
        ActivityEvent(
            actor=actor,
            action=action,
            target_type="printer",
            target_id=change.printer_id,
            sentence=sentence,
            detail=detail,
            items=items,
            changes={
                "spool_id": value_change(before and str(before.id), after and str(after.id)),
                "since": value_change(
                    move.before.since and move.before.since.isoformat(), move.since.isoformat()
                ),
            },
            facts={
                "slot_kind": change.slot_kind.value,
                "channel": change.channel,
                **(facts or {}),
            },
            undo=history.while_unchanged(*values, *also_needs),
            ends_undo=history.changed(*values),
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
