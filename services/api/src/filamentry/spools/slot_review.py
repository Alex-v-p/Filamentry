"""Confirmed prints that a slot change contradicts: charged to a spool that was not there."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import ColumnElement, and_, func, or_, select, true
from sqlalchemy.orm import Session

from filamentry.spools.contracts import AttemptToReview, SlotKind
from filamentry.spools.models import AttemptUsage, SettlementLine, SlotInterval


def charged_during(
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
    return or_(
        AttemptUsage.started_at.is_(None),
        AttemptUsage.started_at >= since,
        AttemptUsage.uses.is_(None),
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
