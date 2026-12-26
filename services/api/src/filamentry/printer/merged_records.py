"""Which merged records a print is reported with, so that the owner's answers about them count.

At a weighing the owner can say that a print hadn't started yet. That answer is about one record.
When the printer started the print again, it is only about a later part of it: the first part had
used filament by then, so the whole print lies around that weighing.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter
from filamentry.printer.contracts import AttemptOrigin
from filamentry.printer.models import Attempt
from filamentry.spools import service as spools

# The entries of a weighing and of a typed amount. Both name the print that they were about.
_WEIGHINGS = ("spool.weighed", "spool.amount_estimated")

_ALL = 10_000


def reported_ids(session: Session, attempt: Attempt) -> tuple[UUID, ...]:
    """``PrintReport.merged_ids`` for this print.

    STOPGAP(merged-parts): ``spools`` can't be told that a record is only a part of the print, so
    "Before it started" about one would move the start of the whole print. A record is left out
    once a weighing about it counts and fell after the start of the print: by the times alone the
    weighing then is during the print, and the form asks what came off after it. "I'm not sure"
    doesn't count as a weighing, so its record stays in. Goes when ``PrintReport`` has the parts.
    """
    merged = _merged_into(session, attempt.id)
    parts = [one for one in (attempt, *merged) if one.origin == AttemptOrigin.OBSERVED]

    # Any other record is a second one of the same stretch, and an answer about it is about all.
    if len(parts) > 1:
        merged = [one for one in merged if not _was_weighed_during(session, attempt, one)]

    return tuple(one.id for one in merged)


def _merged_into(session: Session, attempt_id: UUID) -> Sequence[Attempt]:
    """Every record that is part of this print, also through another one that was merged itself."""
    merged = (
        select(Attempt.id).where(Attempt.merged_into_id == attempt_id).cte("merged", recursive=True)
    )
    merged = merged.union(select(Attempt.id).where(Attempt.merged_into_id == merged.c.id))

    return session.scalars(
        select(Attempt).where(Attempt.id.in_(select(merged.c.id))).order_by(Attempt.id)
    ).all()


def _was_weighed_during(session: Session, attempt: Attempt, record: Attempt) -> bool:
    """Whether a weighing about this record counts and was made after the whole print began."""
    began_at = None if attempt.joined_late else attempt.started_at
    entries, _ = activity.list_events(
        session, ActivityFilter(item_ids=(record.id,), actions=_WEIGHINGS), limit=_ALL
    )
    spool_ids = {entry.target_id for entry in entries if entry.target_id is not None}

    return any(
        line.during_attempt_id == record.id
        and line.not_counted is None
        and (began_at is None or line.happened_at is None or line.happened_at >= began_at)
        for spool_id in sorted(spool_ids)
        for line in spools.spool_history(session, spool_id, limit=_ALL, offset=0)[0]
    )
