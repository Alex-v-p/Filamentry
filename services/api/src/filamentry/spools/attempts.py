"""Rows of an attempt's usage, shared by settling, linking and reading back."""

from collections.abc import Iterable, Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, joinedload

from filamentry.core.clock import utc_now
from filamentry.spools.models import AttemptUsage, LedgerEntry, SettlementLine


def lock_attempt(session: Session, attempt_id: UUID) -> AttemptUsage:
    """The attempt's row, created when this module first hears of it. Always the first lock."""
    now = utc_now()
    session.execute(
        insert(AttemptUsage)
        .values(
            attempt_id=attempt_id,
            simulated=False,
            settlement_number=0,
            is_voided=False,
            is_removed=False,
            same_print_open=False,
            merged_ids=[],
            later_part_ids=[],
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=[AttemptUsage.attempt_id])
    )

    return session.scalars(
        select(AttemptUsage)
        .where(AttemptUsage.attempt_id == attempt_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()


def active_lines(session: Session, attempt_id: UUID) -> Sequence[SettlementLine]:
    return session.scalars(
        select(SettlementLine)
        .options(joinedload(SettlementLine.booking, innerjoin=True))
        .where(SettlementLine.attempt_id == attempt_id, SettlementLine.superseded_by_id.is_(None))
        .order_by(SettlementLine.channel, SettlementLine.id)
        .execution_options(populate_existing=True)
    ).all()


def entries_of(session: Session, line_ids: Iterable[UUID]) -> Sequence[LedgerEntry]:
    """The entries that deducted these lines, without the ones that compensate."""
    return session.scalars(
        select(LedgerEntry)
        .where(LedgerEntry.settlement_line_id.in_(set(line_ids)), LedgerEntry.reverses_id.is_(None))
        .order_by(LedgerEntry.id)
    ).all()
