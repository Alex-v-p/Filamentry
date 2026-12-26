"""Which spool is in which slot, as the owner says it. Never derived from a printer report."""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.activity.sentences import moment
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.spools import history, history_slot_text
from filamentry.spools.contracts import SlotChange, SlotChangeResult, SlotKind, SlotStart
from filamentry.spools.history_format import slot_name
from filamentry.spools.history_slot_text import SlotContent, SlotMove
from filamentry.spools.inputs import past_instant
from filamentry.spools.left_slots import (
    emptied_with,
    leave_empty,
    left_for,
    stay_since_same_moment,
)
from filamentry.spools.models import SlotInterval, Spool
from filamentry.spools.slot_history import (
    ReplacedIntervals,
    content_of,
    record_change,
    running_print,
    spools_in,
    with_others,
)
from filamentry.spools.slot_reading import NO_PRINTER, reaches, row_before, to_assignment
from filamentry.spools.slot_review import charged_during
from filamentry.spools.stock import lock_spools_in_use, refuse_other_kind, refuse_retired
from filamentry.spools.stock_watch import StockWatch

__all__ = ["NO_PRINTER", "assign_slot", "clear_slot", "lock_slots", "unload_spool"]

# Slot changes are rare and touch several rows, so they simply run one after the other.
_SLOTS_LOCK = 7_302_051


def lock_slots(session: Session) -> None:
    """Take this before any spool lock."""
    session.execute(select(func.pg_advisory_xact_lock(_SLOTS_LOCK)))


def assign_slot(
    session: Session, actor: Actor, change: SlotChange, *, demo_at: datetime | None = None
) -> SlotChangeResult:
    """Records what is in a slot since a moment, which may lie in the past.

    That moment can't lie before the last change of the slot. With ``move`` the spool leaves the
    slot it is recorded in, which is empty from then on. Saying the same again changes nothing.
    Which spools a running or unconfirmed print holds follows from this by itself. Settled prints
    that were charged to a spool that was not in that slot after all are returned for review, never
    changed.

    ``demo_at`` is only for loading the sample data; no route gives it. The history entry then is
    a sample from that moment of the recording and can't be undone.
    """
    _check_slot(change.slot_kind, change.channel)

    if change.slot_kind is SlotKind.UNKNOWN and change.spool_id is None:
        raise InvalidInputError("An unknown slot cannot be empty. Choose the spool that is in it.")

    lock_slots(session)
    since = _stated_moment(change)
    named = [] if change.spool_id is None else [change.spool_id]
    # Any spool can turn out to be the one that a print uses.
    spools = lock_spools_in_use(session, named)
    spool = None if change.spool_id is None else spools[change.spool_id]

    if spool is not None:
        refuse_retired(spool)

        if change.simulated is not None:
            refuse_other_kind(spool, simulated=change.simulated)

    later_here = _intervals_from(session, change, since)
    current = next((row for row in later_here if row.loaded_until is None), None)

    if (
        current is not None
        and current.spool_id == change.spool_id
        and _says_the_same(current, change, since)
    ):
        return SlotChangeResult(False, to_assignment(current), ())

    # The same content in the slot, recorded as being there since another moment.
    is_new_start = current is not None and current.spool_id == change.spool_id

    if not is_new_start:
        _refuse_moved_print(change)

    elsewhere = [] if spool is None else _spool_intervals_from(session, spool.id, since)
    elsewhere = [row for row in elsewhere if row not in later_here]

    # Another start of the same content: the spool also left the other slot at that moment.
    emptied_before: list[SlotInterval] = []

    if is_new_start and current is not None:
        emptied_before = emptied_with(session, current)

    left_before = left_for(session, emptied_before, change.spool_id)
    came_from = [row for row, _ in left_before]
    otherwise_elsewhere = [row for row in elsewhere if row not in came_from]

    if spool is not None and otherwise_elsewhere and not change.move:
        raise _in_other_slot(spool, otherwise_elsewhere[-1])

    _refuse_before_last_change(
        session, change, since, otherwise_elsewhere, came_from, is_new_start=is_new_start
    )

    # The same spool in the same slot stays right. Read this before the intervals are ended.
    wrong_intervals = [row for row in later_here if row.spool_id != change.spool_id] + elsewhere
    attempts_to_review = charged_during(session, wrong_intervals, since, change.channel)

    open_elsewhere = [row for row in elsewhere if row.loaded_until is None]
    left_slots = [(SlotKind(row.slot_kind), row.channel) for row in open_elsewhere]

    # Its start was said too early, so what was in the slot before it stayed longer.
    # ASSUMPTION(start-moved-later): prints from the time in between that were already confirmed
    # with this spool stay as they are, and aren't returned for review.
    before_it = None
    stayed_until = since

    if is_new_start and current is not None and current.loaded_from < since:
        before_it = row_before(session, current)

        if before_it is not None:
            stayed_until = _would_have_stayed_until(session, before_it, current, since)

    replaced = ReplacedIntervals()
    watch = StockWatch(session)

    with watch:
        if is_new_start and current is not None and current.loaded_from < since:
            replaced.start_later(current, before_it, stayed_until, utc_now())
            # First what must go, so that two rows of one slot never overlap.
            session.flush()

            if before_it is not None:
                before_it.loaded_until = stayed_until
        else:
            replaced.end([*later_here, *elsewhere], since, utc_now())

        replaced.void(emptied_before, utc_now())
        session.flush()

        # Until it moved, the spool was still in the slot that it came from.
        for row, empty in left_before:
            replaced.stay_until(row, min(since, empty.loaded_until or since))

        session.flush()

        for empty in emptied_before:
            if change.spool_id is not None and empty not in [one for _, one in left_before]:
                until = min(since, empty.loaded_until or since)
                stay_since_same_moment(session, change.spool_id, empty, until, replaced)

        interval = SlotInterval(
            printer_id=change.printer_id,
            slot_kind=change.slot_kind,
            channel=change.channel,
            spool_id=change.spool_id,
            loaded_from=since,
            start_given=_start_given(change),
        )
        session.add(interval)
        session.flush()
        replaced.added = interval.id
        leave_empty(
            session, [*open_elsewhere, *emptied_before], since, _start_given(change), replaced
        )

    recorded = [*later_here, *elsewhere, interval]
    called = spools_in(session, recorded if before_it is None else [*recorded, before_it])
    before = content_of(current, called)
    move = SlotMove(
        kind=change.slot_kind,
        channel=change.channel,
        before=before,
        after=content_of(interval, called),
        since=since,
        left_slots=left_slots,
    )

    facts = {}
    also_needs = []
    others: tuple[LinkedItem, ...] = ()

    if is_new_start:
        words = history_slot_text.slot_start_changed(actor, move, change.moves_print)

        if change.moves_print is not None:
            facts["moved_attempt_id"] = str(change.moves_print.id)
            # Undoing takes the move back too, which a newer correction of the print forbids.
            also_needs.append(history.usage(change.moves_print.id))
    else:
        words = history_slot_text.slot_changed(actor, move)
        others = running_print(change)

    record_change(
        session,
        actor,
        "slot.assigned",
        change,
        move,
        sentence=words.sentence,
        detail=words.detail,
        items=(*with_others(words.items, called), *others),
        moved=[one for one in (before.spool, spool) if one is not None],
        replaced=replaced,
        left=[*elsewhere, *emptied_before],
        facts=facts,
        also_needs=also_needs,
        demo_at=demo_at,
    )

    return SlotChangeResult(
        changed=True,
        assignment=to_assignment(interval),
        attempts_to_review=attempts_to_review,
        prints_with_open_lines=watch.opened,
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
    lock_spools_in_use(session)
    since = _stated_moment(change)
    rows = _intervals_from(session, change, since)

    if not rows:
        return False

    _refuse_before_last_change(session, change, since, elsewhere=(), is_new_start=False)

    called = spools_in(session, rows)
    before = content_of(rows[-1], called)

    # A spool that had left this slot already may be in another one now.
    was_in_it = rows[-1].loaded_until is None
    move = SlotMove(
        kind=change.slot_kind,
        channel=change.channel,
        before=before,
        after=SlotContent(known=False),
        since=since,
    )

    replaced = ReplacedIntervals()

    with StockWatch(session):
        replaced.end(rows, since, utc_now())

    words = history_slot_text.slot_changed(actor, move)
    record_change(
        session,
        actor,
        "slot.cleared",
        change,
        move,
        sentence=words.sentence,
        detail=words.detail,
        items=(*with_others(words.items, called), *running_print(change)),
        moved=[before.spool] if before.spool is not None and was_in_it else [],
        replaced=replaced,
    )

    return True


def unload_spool(
    session: Session, spool_id: UUID, at: datetime, replaced: ReplacedIntervals
) -> Sequence[SlotInterval]:
    """The spool leaves the printer, and its slot is empty from then on. Requires ``lock_slots``.
    Returns where it was."""
    rows = _spool_intervals_from(session, spool_id, at)
    was_in = [row for row in rows if row.loaded_until is None]
    replaced.end(rows, at, utc_now())
    session.flush()
    leave_empty(session, was_in, at, SlotStart.JUST_NOW, replaced)

    return rows


def _stated_moment(change: SlotChange) -> datetime:
    """On the clock of the printer. "I don't know" counts from the moment of saving."""
    now = change.now or utc_now()

    if change.since_unknown and change.since is not None:
        raise InvalidInputError("Give the time, or say that you don't know it.")

    return past_instant(change.since, now)


def _start_given(change: SlotChange) -> SlotStart:
    if change.since_unknown:
        return SlotStart.UNKNOWN

    return SlotStart.JUST_NOW if change.since is None else SlotStart.ENTERED


def _says_the_same(current: SlotInterval, change: SlotChange, since: datetime) -> bool:
    """Whether the owner says nothing new about the start of what is in the slot already.

    "Just now" is only the first choice in the form, so it doesn't correct an earlier answer.
    """
    given = _start_given(change)

    if given is SlotStart.JUST_NOW:
        return True

    is_same_time = given is SlotStart.UNKNOWN or current.loaded_from == since

    return current.start_given == given and is_same_time


def _refuse_before_last_change(
    session: Session,
    change: SlotChange,
    since: datetime,
    elsewhere: Sequence[SlotInterval],
    came_from: Sequence[SlotInterval] = (),
    *,
    is_new_start: bool,
) -> None:
    """What was said about an earlier time stays: another content can only follow it.

    At the same moment the change saved last counts. Of the content that is there now the start
    can move to a later time, or back up to the change before it. ``came_from``: where its spool
    was until that start, so the end of those rows is no change of its own.
    """
    of_slot = sorted(
        _intervals_from(session, change, datetime.min.replace(tzinfo=UTC)),
        key=lambda row: row.loaded_from,
    )

    if is_new_start:
        of_slot = of_slot[:-1]

    changes = [row.loaded_from for row in of_slot[-1:]]
    # The slot that the spool came from.
    changes += [row.loaded_until or row.loaded_from for row in elsewhere]
    changes += [row.loaded_from for row in came_from]

    # A slot that was set to unknown changed when its last content ended.
    if of_slot and not is_new_start and of_slot[-1].loaded_until is not None:
        changes.append(of_slot[-1].loaded_until)

    last_change = max(changes, default=None)

    if last_change is not None and since < last_change:
        raise InvalidInputError(
            f"Choose a time after {moment(last_change)}. That's when this slot last changed.",
            code="before_last_change",
            context={"last_change": last_change.isoformat()},
        )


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
        .where(slot, reaches(since))
        .order_by(SlotInterval.loaded_from)
        .execution_options(populate_existing=True)
    ).all()


def _spool_intervals_from(
    session: Session, spool_id: UUID, since: datetime
) -> Sequence[SlotInterval]:
    return session.scalars(
        select(SlotInterval)
        .where(SlotInterval.spool_id == spool_id, reaches(since))
        .order_by(SlotInterval.loaded_from)
        .execution_options(populate_existing=True)
    ).all()


def _would_have_stayed_until(
    session: Session, before: SlotInterval, current: SlotInterval, since: datetime
) -> datetime:
    """Until when ``before`` was in the slot, if ``current`` only went in at ``since``.

    The history tells what the owner had said until then: the slot can also have been set to
    unknown at the very moment at which the next content went in.
    """
    assert before.loaded_until is not None  # noqa: S101 - something came after it
    until: datetime | None = before.loaded_until
    # Two empty rows never follow each other, so one of them has a spool.
    about = before.spool_id or current.spool_id
    row_id: UUID | None = current.id

    # A start that was corrected before replaced another row, which has the older answer.
    while about is not None and row_id is not None:
        entry = history.entry_of_slot_content(session, about, row_id)

        if entry is None or str(before.id) not in entry.facts["ended_intervals"]:
            break

        said_until = entry.facts["ended_intervals"][str(before.id)]["until"]
        until = None if said_until is None else datetime.fromisoformat(said_until)
        row_id = _replaced_start(session, entry.facts["voided_intervals"], current)

    ends = [since] if until is None else [since, until]

    if before.spool_id is not None:
        ends += _left_since(session, before)

    return max(before.loaded_until, min(ends))


def _replaced_start(
    session: Session, voided_ids: Sequence[str], current: SlotInterval
) -> UUID | None:
    """The row with the same content and an earlier answer about its start."""
    return session.scalar(
        select(SlotInterval.id).where(
            SlotInterval.id.in_([UUID(row_id) for row_id in voided_ids]),
            SlotInterval.printer_id == current.printer_id,
            SlotInterval.slot_kind == current.slot_kind,
            SlotInterval.channel.is_not_distinct_from(current.channel),
            SlotInterval.spool_id.is_not_distinct_from(current.spool_id),
        )
    )


def _left_since(session: Session, row: SlotInterval) -> list[datetime]:
    """When the spool of this row went in another place, or was used up."""
    assert row.spool_id is not None and row.loaded_until is not None  # noqa: S101 - by the caller
    later = session.scalars(
        select(SlotInterval.loaded_from).where(
            SlotInterval.spool_id == row.spool_id,
            SlotInterval.voided_at.is_(None),
            SlotInterval.loaded_from >= row.loaded_until,
        )
    ).all()
    retired_at = session.get_one(Spool, row.spool_id).retired_at

    return [*later, *([] if retired_at is None else [retired_at])]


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
