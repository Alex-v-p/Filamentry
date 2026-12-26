"""Confirmed prints that a slot change contradicts: charged to a spool that was not there."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlalchemy.orm import Session

from filamentry.spools.contracts import AttemptToReview
from filamentry.spools.models import AttemptUsage, SettlementLine, SlotInterval
from filamentry.spools.print_rows import certainly_there_from


def charged_during(
    session: Session,
    intervals: Sequence[SlotInterval],
    since: datetime,
) -> tuple[AttemptToReview, ...]:
    """Settled prints from after ``since`` that were charged as these wrong intervals say.

    They were charged to the spool of an interval, on its slot, and began before it left. When the
    interval itself began does not matter: slots are often recorded only after a print, and the
    owner's change contradicts such a print just the same.
    """
    ran_from = certainly_there_from()
    relies_on_interval = [
        and_(
            SettlementLine.spool_id == row.spool_id,
            _charged_on_slot(row),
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
            AttemptUsage.is_voided.is_(False),
            _changed_before_it_began(since),
        )
        .order_by(AttemptUsage.effective_at, SettlementLine.id)
    )

    return tuple(
        AttemptToReview(line.attempt_id, attempt.settlement_number, line.spool_id, line.grams)
        for line, attempt in rows
        if line.spool_id is not None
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


def _charged_on_slot(interval: SlotInterval) -> ColumnElement[bool]:
    """Lines that may have used the slot of a wrong interval."""
    # A line without a channel may have used any slot, so it is included.
    return or_(SettlementLine.channel.is_(None), SettlementLine.channel == interval.channel)
