"""Confirmed prints that a slot change contradicts: charged to a spool that was not there."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlalchemy.orm import Session

from filamentry.spools.contracts import AttemptToReview, SlotChange, SlotKind
from filamentry.spools.logged_uses import known_places
from filamentry.spools.models import AttemptUsage, SettlementLine, SlotInterval
from filamentry.spools.print_rows import (
    PrintRows,
    certainly_there_from,
    load_prints,
    stretch_of,
    uses_of,
)
from filamentry.spools.print_spools import overlaps


@dataclass(frozen=True)
class WrongContent:
    """What was recorded for a slot until a change contradicted it. ``until`` None: until now."""

    spool_id: UUID | None
    channel: int | None
    until: datetime | None

    @classmethod
    def of(cls, row: SlotInterval) -> WrongContent:
        return cls(row.spool_id, row.channel, row.loaded_until)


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
) -> ContradictedPrints:
    """Something else was in the slot since then. ``spool_id`` None: it was empty.

    ``without_content``: from ``charged_beside_no_content``, asked before the change.
    ``left_places`` are the slots that the spool left. The prints on it from there stay as they are,
    because there is no other spool to move their grams to (D4).
    """
    charged = charged_during(session, wrong_here, since)
    from_left_places = charged_during(session, left_places, since)

    if spool_id is None:
        return ContradictedPrints((), None, charged)

    to_ask = tuple(
        sorted({*charged, *without_content}, key=lambda one: (one.ended_by, str(one.attempt_id)))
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
    to_ask = tuple(
        one
        for one in charged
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


def charged_beside_no_content(
    session: Session, change: SlotChange, since: datetime
) -> tuple[AttemptToReview, ...]:
    """Settled prints that used this slot while it was empty or unknown, charged to another spool
    than the one that the change puts in it. Ask before the change (D4, criterion 56).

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
    rows = load_prints(session, [AttemptUsage.attempt_id.in_({one.attempt_id for one in found})])

    return tuple(
        one
        for one in found
        if _used_without_content(rows, rows.attempts[one.attempt_id], one, change)
    )


def _used_without_content(
    rows: PrintRows, attempt: AttemptUsage, line: AttemptToReview, change: SlotChange
) -> bool:
    """The spool of the change itself can have been recorded in the
    slot already, since a moment during the print: until then the slot had no spool."""
    place = (change.slot_kind, change.channel)
    stretch = stretch_of(attempt)
    slots = rows.slots_of(attempt)
    uses = uses_of(attempt)
    start = stretch.looked_from

    if start is None or any(
        row.spool_id is not None
        and (row.slot_kind, row.channel) == place
        and overlaps(row, start, stretch.ended_by)
        and (row.spool_id != change.spool_id or row.loaded_from <= start)
        for row in slots
    ):
        return False

    if all(use.known_when_named is None for use in uses):
        return any((use.slot_kind, use.channel) == place for use in uses)

    # The line itself says from which slot it came, so it doesn't matter where its spool is now.
    if line.channel is not None:
        return line.channel == change.channel

    is_in_a_slot_now = any(
        row.spool_id == line.charged_spool_id
        and row.slot_kind != SlotKind.UNKNOWN
        and overlaps(row, start, stretch.ended_by)
        for row in slots
    )

    return not is_in_a_slot_now and any(
        use.chosen_spool_id == line.charged_spool_id and place in known_places(use, stretch)
        for use in uses
    )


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
