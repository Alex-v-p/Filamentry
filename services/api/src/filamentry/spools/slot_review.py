"""Confirmed prints that a slot change contradicts: charged to a spool that was not there."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlalchemy.orm import Session

from filamentry.spools.contracts import AttemptToReview, SlotChange, SlotKind
from filamentry.spools.logged_uses import Place
from filamentry.spools.models import AttemptUsage, SettlementLine, SlotInterval
from filamentry.spools.open_lines import OpenLine
from filamentry.spools.print_rows import (
    PrintRows,
    certainly_there_from,
    is_logged,
    load_prints,
    places_when_named,
    stretch_of,
    uses_of,
)
from filamentry.spools.print_spools import overlaps


@dataclass(frozen=True)
class WrongContent:
    """What was recorded for a slot until a change contradicted it. ``until`` None: until now."""

    spool_id: UUID | None
    slot_kind: SlotKind
    channel: int | None
    until: datetime | None

    @classmethod
    def of(cls, row: SlotInterval) -> WrongContent:
        return cls(row.spool_id, SlotKind(row.slot_kind), row.channel, row.loaded_until)


@dataclass(frozen=True)
class ContradictedPrints:
    """``to_ask``: whether their grams came off ``move_to_spool_id``. ``staying``: there is no
    other spool to move them to."""

    to_ask: tuple[AttemptToReview, ...]
    move_to_spool_id: UUID | None
    staying: tuple[AttemptToReview, ...]


def contradicted_by_content(
    session: Session,
    wrong_here: Sequence[WrongContent],
    left_places: Sequence[WrongContent],
    since: datetime,
    spool_id: UUID | None,
    without_content: Sequence[AttemptToReview] = (),
    *,
    closed: Collection[OpenLine] = (),
) -> ContradictedPrints:
    """Something else was in the slot since then. ``spool_id`` None: it was empty.

    ``without_content``: from ``charged_beside_no_content``, asked before the change.
    ``left_places`` are the slots that the spool left. The prints on it from there stay as they are,
    because there is no other spool to move their grams to (D4).
    """
    charged = _from_slot(
        session,
        charged_during(session, wrong_here, since),
        {(one.slot_kind, one.channel) for one in wrong_here},
    )
    from_left_places = charged_during(session, left_places, since)

    if spool_id is None:
        return ContradictedPrints((), None, charged)

    # The pre-change scan can have seen an open line that the definite time just ruled out.
    changed = {line.attempt_id for line in closed}
    still_charged = {
        replace(one, settlement_number=session.get_one(AttemptUsage, one.attempt_id).settlement_number)
        if one.attempt_id in changed else one
        for one in without_content
        if OpenLine(one.attempt_id, one.charged_spool_id, one.channel) not in closed
    }
    to_ask = tuple(
        sorted({*charged, *still_charged}, key=lambda one: (one.ended_by, str(one.attempt_id)))
    )

    return ContradictedPrints(to_ask, spool_id if to_ask else None, from_left_places)


def contradicted_by_later_start(
    session: Session,
    too_early: SlotInterval,
    since: datetime,
    before: SlotInterval | None,
) -> ContradictedPrints:
    """The same spool only went in at ``since``. ``before`` was in the slot until its end; None:
    nobody knows what was. From then on nobody knows either."""
    charged = _charged_between(session, too_early, since)
    move_to = None if before is None else before.spool_id
    stayed_until = None if before is None else before.loaded_until
    of_this_slot = _from_slot(
        session, charged, {(SlotKind(too_early.slot_kind), too_early.channel)}
    )
    to_ask = tuple(
        one
        for one in of_this_slot
        if move_to is not None and stayed_until is not None and one.ended_by <= stayed_until
    )

    return ContradictedPrints(
        to_ask, move_to if to_ask else None, tuple(one for one in charged if one not in to_ask)
    )


def both_contradicted(
    by_content: ContradictedPrints, by_later_start: ContradictedPrints
) -> ContradictedPrints:
    """Of one change. A time after "I don't know" can contradict prints in both directions.

    ASSUMPTION(both-directions): there is one question with one spool to move to. It is about the
    prints that the new content contradicts; the other ones stay as they are, and H8 says so.
    """
    if not by_content.to_ask:
        return ContradictedPrints(
            by_later_start.to_ask,
            by_later_start.move_to_spool_id,
            (*by_later_start.staying, *by_content.staying),
        )

    return ContradictedPrints(
        by_content.to_ask,
        by_content.move_to_spool_id,
        (*by_later_start.to_ask, *by_later_start.staying, *by_content.staying),
    )


def charged_during(
    session: Session,
    wrong: Sequence[WrongContent],
    since: datetime,
) -> tuple[AttemptToReview, ...]:
    """Settled prints from after ``since`` that were charged as this wrong content says.

    They were charged to its spool, on its slot, and began before it left. When the content itself
    went in does not matter: slots are often recorded only after a print, and the owner's change
    contradicts such a print just the same.
    """
    ran_from = certainly_there_from()
    relies_on_it = [
        and_(
            SettlementLine.spool_id == one.spool_id,
            _charged_on_slot(one.channel),
            AttemptUsage.effective_at > since,
            true() if one.until is None else ran_from < one.until,
        )
        for one in wrong
        if one.spool_id is not None
    ]

    if not relies_on_it:
        return ()

    return _settled(session, or_(*relies_on_it), _changed_before_it_began(since))


def _from_slot(
    session: Session, found: Sequence[AttemptToReview], places: Collection[Place]
) -> tuple[AttemptToReview, ...]:
    """Those of which the grams came from one of these slots.

    A line without a slot, of a print logged by hand, belongs to the slot that its spool was in when
    the owner named it. A spool that was in no known slot then belongs to none (D4, criterion 64).
    """
    without_slot = {one.attempt_id for one in found if one.channel is None}

    if not without_slot:
        return tuple(found)

    attempts = load_prints(session, [AttemptUsage.attempt_id.in_(without_slot)]).attempts

    return tuple(
        one
        for one in found
        if one.channel is not None
        or not is_logged(attempts[one.attempt_id])
        or places_when_named(attempts[one.attempt_id], one.charged_spool_id) & set(places)
    )


def charged_beside_no_content(
    session: Session, change: SlotChange, since: datetime
) -> tuple[AttemptToReview, ...]:
    """Settled prints that used this slot, charged to another spool than the one that the change
    puts in it, whatever was recorded there. Ask before the change (D4, criterion 56).

    A print logged by hand used the slot when its spool was known to be in it. When that spool was
    in no known slot, nothing says which one the print used, and its spool stays the answer (D4,
    criterion 62).
    """
    if change.spool_id is None:
        return ()

    found = _settled(
        session,
        AttemptUsage.printer_id == change.printer_id,
        AttemptUsage.uses.is_not(None),
        AttemptUsage.is_removed.is_(False),
        AttemptUsage.effective_at > since,
        SettlementLine.spool_id != change.spool_id,
        _charged_on_slot(change.channel),
        _changed_before_it_began(since),
    )

    if not found:
        return ()

    rows = load_prints(
        session, [AttemptUsage.attempt_id.in_({one.attempt_id for one in found})]
    )
    with_spool = session.scalars(
        select(SlotInterval).where(
            SlotInterval.printer_id == change.printer_id,
            SlotInterval.slot_kind == change.slot_kind,
            SlotInterval.channel.is_not_distinct_from(change.channel),
            SlotInterval.spool_id.is_not(None),
            SlotInterval.voided_at.is_(None),
        )
    ).all()

    return tuple(
        one
        for one in found
        if _used_without_content(with_spool, rows, one, change)
    )


def _used_without_content(
    with_spool: Sequence[SlotInterval],
    rows: PrintRows,
    line: AttemptToReview,
    change: SlotChange,
) -> bool:
    """``with_spool``: when this slot had one. A print can stand on a third spool, which isn't
    recorded in the slot: the owner chose it on the form. For one that is, ``charged_during``
    decides. The spool of the change itself, there since the start, leaves nothing to ask."""
    attempt = rows.attempts[line.attempt_id]
    place = (change.slot_kind, change.channel)
    stretch = stretch_of(attempt)
    start = stretch.looked_from

    if start is None or any(
        overlaps(row, start, stretch.ended_by)
        and (
            row.spool_id == line.charged_spool_id
            or (row.spool_id == change.spool_id and row.loaded_from <= start)
        )
        for row in with_spool
    ):
        return False

    if not is_logged(attempt):
        return any((use.slot_kind, use.channel) == place for use in uses_of(attempt))

    # The line, or else its spool, says from which slot it came. Where that spool is now doesn't
    # matter: it can have been moved by the first save of a swap.
    if line.channel is not None:
        return line.channel == change.channel

    # A previous move onto the holder can leave both lines on this spool.
    # The numbered feeder line already accounts for this slot.
    if change.channel is not None and any(
        other.spool_id == line.charged_spool_id and other.channel == change.channel
        for other in rows.lines.get(line.attempt_id, [])
    ):
        return False

    return place in places_when_named(attempt, line.charged_spool_id)


def _charged_between(
    session: Session, too_early: SlotInterval, since: datetime
) -> tuple[AttemptToReview, ...]:
    """Settled prints charged to the spool of this row that were over before it went in after all.

    ``too_early`` says that it was there from its start on, but that was only at ``since``. Prints
    that had ended before the row began have nothing to do with this change.
    """
    if too_early.spool_id is None:
        return ()

    return _settled(
        session,
        SettlementLine.spool_id == too_early.spool_id,
        _charged_on_slot(too_early.channel),
        AttemptUsage.effective_at > too_early.loaded_from,
        AttemptUsage.effective_at <= since,
    )


def _settled(session: Session, *conditions: ColumnElement[bool]) -> tuple[AttemptToReview, ...]:
    rows = session.execute(
        select(SettlementLine, AttemptUsage)
        .join(AttemptUsage, AttemptUsage.attempt_id == SettlementLine.attempt_id)
        .where(
            *conditions,
            SettlementLine.superseded_by_id.is_(None),
            AttemptUsage.is_voided.is_(False),
        )
        .order_by(AttemptUsage.effective_at, SettlementLine.id)
    )

    return tuple(
        AttemptToReview(
            attempt_id=line.attempt_id,
            settlement_number=attempt.settlement_number,
            charged_spool_id=line.spool_id,
            grams=line.grams,
            ended_by=attempt.effective_at,
            channel=line.channel,
        )
        for line, attempt in rows
        if line.spool_id is not None and attempt.effective_at is not None
    )


def _changed_before_it_began(since: datetime) -> ColumnElement[bool]:
    """A print that began before the change keeps its spool, and gets the new one too.

    Of a print that was never reported nobody knows its slots, so it is returned all the same.
    """
    known_from = func.coalesce(AttemptUsage.started_at, AttemptUsage.first_seen_at)

    return or_(
        known_from.is_(None),
        known_from >= since,
        AttemptUsage.uses.is_(None),
    )


def _charged_on_slot(channel: int | None) -> ColumnElement[bool]:
    """Lines that may have used the slot with this number."""
    # A line without a channel may have used any slot, so it is included.
    return or_(SettlementLine.channel.is_(None), SettlementLine.channel == channel)
