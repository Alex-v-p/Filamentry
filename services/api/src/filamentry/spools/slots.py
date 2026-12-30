"""Which spool is in which slot, as the owner says it. Never derived from a printer report."""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.activity.sentences import moment
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.spools import history, history_slot_text
from filamentry.spools.contracts import (
    PRINTS_WITH_OTHER_LINES_FACT,
    AttemptToReview,
    SlotChange,
    SlotChangeResult,
    SlotKind,
    SlotStart,
)
from filamentry.spools.history_format import slot_name
from filamentry.spools.history_slot_text import SlotContent, SlotMove
from filamentry.spools.left_slots import just_left, leave_at, leave_empty, left_by
from filamentry.spools.models import SlotInterval, Spool
from filamentry.spools.open_lines import (
    NOTHING_REOPENED,
    OPENED_FACT,
    SpoolsThatLeft,
    joined_prints,
)
from filamentry.spools.reopened_prints import (
    PrintsAtStart,
    UncertainSlotLines,
    joined_without_line,
    lock_prints_during,
    prints_during,
)
from filamentry.spools.slot_history import (
    ReplacedIntervals,
    content_of,
    record_change,
    running_print,
    spools_in,
    with_others,
)
from filamentry.spools.slot_reading import (
    intervals_from,
    row_before,
    spool_intervals_from,
    to_assignment,
)
from filamentry.spools.slot_review import (
    ContradictedPrints,
    WrongContent,
    both_contradicted,
    charged_beside_no_content,
    charged_during,
    contradicted_by_content,
    contradicted_by_later_start,
)
from filamentry.spools.slot_starts import (
    can_have_given,
    last_known_start,
    says_the_same,
    start_given,
    starts_later,
    stated_moment,
    would_have_stayed_until,
)
from filamentry.spools.stock import lock_spools_in_use, refuse_other_kind, refuse_retired
from filamentry.spools.stock_watch import StockWatch

__all__ = [
    "assign_slot",
    "charged_to_slot",
    "clear_slot",
    "lock_slots",
    "prints_of_slot_change",
    "unload_spool",
]

# Slot changes are rare and touch several rows, so they simply run one after the other.
_SLOTS_LOCK = 7_302_051


def lock_slots(session: Session) -> None:
    """Take this before any spool lock."""
    session.execute(select(func.pg_advisory_xact_lock(_SLOTS_LOCK)))


def prints_of_slot_change(session: Session, change: SlotChange) -> list[UUID]:
    """The confirmed prints that ``assign_slot`` can open or close. For whoever holds the prints
    themselves, which comes before everything that it locks."""
    return prints_during(session, change, stated_moment(change))


def assign_slot(
    session: Session, actor: Actor, change: SlotChange, *, demo_at: datetime | None = None
) -> SlotChangeResult:
    """Records what is in a slot since a moment, which may lie in the past.

    That moment can't lie before the last change of the slot. With ``move`` the spool leaves the
    slot it is recorded in, which is empty from then on. Saying the same again changes nothing.
    Which spools a running or unconfirmed print holds follows from this by itself. Settled prints
    that were charged to a spool that was not in that slot after all are returned for review, and
    their grams never change here. Those for which there is no other spool are returned apart.

    When the start of what is in the slot moves into a settled print, that print gets an open line
    for the spool that was there before, or for an unknown one.

    ``demo_at`` is only for loading the sample data; no route gives it. The history entry then is
    a sample from that moment of the recording and can't be undone.
    """
    _check_slot(change.slot_kind, change.channel)

    if change.slot_kind is SlotKind.UNKNOWN and change.spool_id is None:
        raise InvalidInputError("An unknown slot cannot be empty. Choose the spool that is in it.")

    since = stated_moment(change)
    prints = lock_prints_during(session, change, since)
    lock_slots(session)
    named = [] if change.spool_id is None else [change.spool_id]
    # Any spool can turn out to be the one that a print uses.
    spools = lock_spools_in_use(session, named)
    spool = None if change.spool_id is None else spools[change.spool_id]

    if spool is not None:
        refuse_retired(spool)

        if change.simulated is not None:
            refuse_other_kind(spool, simulated=change.simulated)

    later_here = intervals_from(session, change, since)
    current = next((row for row in later_here if row.loaded_until is None), None)

    if (
        current is not None
        and current.spool_id == change.spool_id
        and says_the_same(current, change, since)
    ):
        return SlotChangeResult(False, to_assignment(current), ())

    # The same content in the slot, recorded as being there since another moment.
    is_new_start = current is not None and current.spool_id == change.spool_id

    if not is_new_start:
        _refuse_moved_print(change)

    elsewhere = [] if spool is None else spool_intervals_from(session, spool.id, since)
    elsewhere = [row for row in elsewhere if row not in later_here]

    # Another start of the same content: the spool also left the other slot at that moment.
    left = left_by(session, current) if is_new_start and current is not None else None
    came_from = [] if left is None else [left.row]
    otherwise_elsewhere = [row for row in elsewhere if row not in came_from]

    if spool is not None and otherwise_elsewhere and not change.move:
        raise _in_other_slot(spool, otherwise_elsewhere[-1])

    _refuse_before_last_change(
        session, change, since, otherwise_elsewhere, came_from, is_new_start=is_new_start
    )

    # Read this before the intervals are ended.
    wrong_here = [WrongContent.of(row) for row in later_here if row.spool_id != change.spool_id]
    left_places = [WrongContent.of(row) for row in elsewhere]
    without_content = charged_beside_no_content(session, change, since)

    open_elsewhere = [row for row in elsewhere if row.loaded_until is None]
    left_slots = [(SlotKind(row.slot_kind), row.channel) for row in open_elsewhere]

    if left is None:
        left = just_left(open_elsewhere)

    # Its start was said too early, so what was in the slot before it stayed longer.
    too_early = current if current is not None and starts_later(current, change, since) else None
    before_it = None
    stayed_until = since

    if too_early is not None:
        before_it = row_before(session, too_early)

        if before_it is not None:
            stayed_until = would_have_stayed_until(session, before_it, too_early, since)

    # "I don't know" said nothing about confirmed prints, so the time from before that counts.
    last_known = last_known_start(session, current) if is_new_start and current else None
    before_last_known = None if last_known is None else row_before(session, last_known)

    at_start = (
        PrintsAtStart(session, current, since)
        if is_new_start and current is not None and current.spool_id is not None
        else None
    )
    uncertain = UncertainSlotLines(session, prints)
    already_joined = joined_without_line(session, prints) if change.since_unknown else set()
    left_prints = SpoolsThatLeft(session, prints, only_by_hand=True)
    replaced = ReplacedIntervals()
    watch = StockWatch(session)

    with watch:
        if too_early is not None:
            replaced.start_later(too_early, before_it, stayed_until, utc_now())
            # First what must go, so that two rows of one slot never overlap.
            session.flush()

            if before_it is not None:
                before_it.loaded_until = stayed_until
        else:
            replaced.end([*later_here, *elsewhere], since, utc_now())

        if left is not None and left.empty is not None:
            replaced.void([left.empty], utc_now())

        session.flush()

        if left is not None:
            leave_at(session, left, since, start_given(change), replaced)

        interval = SlotInterval(
            printer_id=change.printer_id,
            slot_kind=change.slot_kind,
            channel=change.channel,
            spool_id=change.spool_id,
            loaded_from=since,
            start_given=start_given(change),
        )
        session.add(interval)
        session.flush()
        replaced.added = interval.id
        reopened = NOTHING_REOPENED

        if at_start is not None and current is not None:
            reopened = at_start.follow(
                uncertain.definite_openings(current),
                since_unknown=change.since_unknown,
            )

        swap_lines = uncertain.follow()

    if too_early is None:
        contradicted = contradicted_by_content(
            session,
            wrong_here,
            left_places,
            since,
            change.spool_id,
            without_content,
            closed=swap_lines.closed,
        )
    else:
        contradicted = ContradictedPrints((), None, ())

    if last_known is not None and last_known.loaded_from < since:
        # ASSUMPTION(start-unknown): "I don't know" doesn't say that the spool from before was
        # there until now, so it asks nothing about confirmed prints. The next known time does.
        can_ask = not change.since_unknown and can_have_given(session, before_last_known)
        contradicted = both_contradicted(
            contradicted,
            contradicted_by_later_start(
                session, last_known, since, before_last_known if can_ask else None
            ),
        )

    asked = {one.attempt_id for one in (*contradicted.to_ask, *contradicted.staying)}
    closed_in = left_prints.close_lines(besides=asked)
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

    # With another start, a line for the spool of the slot itself only says what the print held
    # already, and it is kept when moved grams go back. So undoing that move stays possible.
    held_already: frozenset[UUID] = frozenset()

    if spool is not None and is_new_start:
        held_already = joined_prints(reopened.opened, spool.id)

    facts = reopened.as_facts()
    # Undo can return a line to the form without a saved line when it joined by a definite swap.
    facts[OPENED_FACT] += [
        line.as_fact()
        for line in swap_lines.opened
        if line.spool_id == change.spool_id and line in already_joined
    ]
    facts[PRINTS_WITH_OTHER_LINES_FACT] = [
        str(attempt_id) for attempt_id in sorted(set(reopened.attempt_ids) | swap_lines.booked_in)
    ]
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
        left=[*otherwise_elsewhere, *([] if left is None else [left.row])],
        facts=facts,
        also_needs=also_needs,
        changed_prints=sorted((reopened.booked_in - held_already) | closed_in),
        demo_at=demo_at,
    )

    return SlotChangeResult(
        changed=True,
        assignment=to_assignment(interval),
        attempts_to_review=contradicted.to_ask,
        prints_with_open_lines=tuple(
            sorted({*watch.opened, *reopened.opened_in, *swap_lines.opened_in})
        ),
        review_to_spool_id=contradicted.move_to_spool_id,
        attempts_that_stay=contradicted.staying,
    )


def charged_to_slot(session: Session, change: SlotChange) -> tuple[AttemptToReview, ...]:
    """Settled prints from after the moment of the change, charged to what is in the slot now.

    They stay as they are when the slot is set to unknown. Ask before ``clear_slot``.
    """
    since = stated_moment(change)
    rows = intervals_from(session, change, since)

    return charged_during(session, [WrongContent.of(row) for row in rows], since)


def clear_slot(session: Session, actor: Actor, change: SlotChange) -> bool:
    """The owner no longer knows what is in the slot, or took the spool out of an unknown slot.

    ``change.spool_id`` is only used for an unknown slot. Returns False when nothing was recorded.
    """
    _check_slot(change.slot_kind, change.channel)

    if change.slot_kind is SlotKind.UNKNOWN and change.spool_id is None:
        raise InvalidInputError("Choose the spool that you took out.")

    _refuse_moved_print(change)
    since = stated_moment(change)
    prints = lock_prints_during(session, change, since)
    lock_slots(session)
    lock_spools_in_use(session)
    rows = intervals_from(session, change, since)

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

    uncertain = UncertainSlotLines(session, prints)

    with StockWatch(session):
        replaced.end(rows, since, utc_now())
        if change.since_unknown:
            for row in rows:
                if row.id in replaced.ended:
                    row.uncertain_end = since
        swap_lines = uncertain.follow()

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
        facts={PRINTS_WITH_OTHER_LINES_FACT: [str(one) for one in sorted(swap_lines.booked_in)]},
    )

    return True


def unload_spool(
    session: Session, spool_id: UUID, at: datetime, replaced: ReplacedIntervals
) -> Sequence[SlotInterval]:
    """The spool leaves the printer, and its slot is empty from then on. Requires ``lock_slots``.
    Returns where it was."""
    rows = spool_intervals_from(session, spool_id, at)
    was_in = [row for row in rows if row.loaded_until is None]
    # It can have gone in after the caller read the clock of the recording.
    at = max([at, *(row.loaded_from for row in was_in)])
    replaced.end(rows, at, utc_now())
    session.flush()

    for row in was_in:
        leave_empty(session, row, at, SlotStart.JUST_NOW, replaced)

    return rows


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
        intervals_from(session, change, datetime.min.replace(tzinfo=UTC)),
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
