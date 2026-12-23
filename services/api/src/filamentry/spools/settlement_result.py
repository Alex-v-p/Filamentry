"""What a settlement did, read back from the ledger."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.signals import Provenance
from filamentry.spools.attempts import active_lines, entries_of, is_complete
from filamentry.spools.balance import is_contained
from filamentry.spools.contracts import LineEffect, SettledLine, SettlementResult
from filamentry.spools.models import AttemptUsage, SettlementLine, WeighIn
from filamentry.spools.stock import load_books


def describe_settlement(session: Session, attempt_id: UUID, changed: bool) -> SettlementResult:
    """The settlement that counts now. ``changed`` tells whether this request made it."""
    attempt = session.get_one(AttemptUsage, attempt_id)
    lines = active_lines(session, attempt_id)
    spool_ids = {line.spool_id for line in lines if line.spool_id is not None}
    books = load_books(session, spool_ids)
    entries = entries_of(session, {line.id for line in lines})
    described = []

    for line in lines:
        book = None if line.spool_id is None else books[line.spool_id]
        reading = None if book is None else book.reading
        occurred = [entry.occurred_at for entry in entries if entry.settlement_line_id == line.id]
        described.append(
            SettledLine(
                spool_id=line.spool_id,
                channel=line.channel,
                grams=line.grams,
                effect=_effect(attempt, line, occurred, reading),
                net_g=None if book is None else book.balance.net_g,
                provenance=Provenance(line.provenance),
                after_weigh_in_g=line.after_weigh_in_g,
            )
        )

    return SettlementResult(
        number=attempt.settlement_number,
        changed=changed,
        complete=is_complete(lines),
        lines=tuple(described),
    )


def _effect(
    attempt: AttemptUsage,
    line: SettlementLine,
    occurred: Sequence[datetime],
    reading: WeighIn | None,
) -> LineEffect:
    if attempt.simulated:
        return LineEffect.HISTORY_ONLY
    if line.grams is None:
        return LineEffect.UNKNOWN_GRAMS
    if line.spool_id is None:
        return LineEffect.HISTORY_ONLY

    assert attempt.effective_at is not None  # noqa: S101 - set at the first settlement
    took_effect_at = max(occurred, default=attempt.effective_at)

    if is_contained(took_effect_at, reading):
        return LineEffect.ALREADY_WEIGHED

    return LineEffect.DEDUCTED
