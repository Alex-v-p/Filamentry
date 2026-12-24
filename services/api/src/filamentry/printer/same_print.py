"""Whether two records may be about one and the same print. Only the owner makes them one."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.printer.contracts import AttemptOrigin
from filamentry.printer.models import Attempt


def _interval(attempt: Attempt) -> tuple[datetime, datetime] | None:
    start = attempt.started_at or attempt.ended_after or attempt.ended_by

    if start is None:
        return None

    return start, attempt.ended_by or utc_now()


def may_be_one_print(first: Attempt, second: Attempt) -> bool:
    origins = {first.origin, second.origin}
    observed = [item for item in (first, second) if item.observed_job_id is not None]

    if origins - {AttemptOrigin.OBSERVED, AttemptOrigin.MANUAL} or len(observed) != 1:
        return False

    if first.simulated != second.simulated:
        return False

    for name in ("printer_id", "plate_id", "planned_run_id"):
        values = {getattr(first, name), getattr(second, name)} - {None}

        if len(values) > 1:
            return False

    if first.usage_confirmed and second.usage_confirmed:
        return False

    times = _interval(first)
    other = _interval(second)

    if times is None or other is None:
        return False

    return times[0] <= other[1] and other[0] <= times[1]


def merge_candidates(session: Session, attempt: Attempt) -> list[UUID]:
    """Attempts that may describe the same print. Only the owner merges them."""
    times = _interval(attempt)

    if times is None or attempt.origin == AttemptOrigin.IMPORTED:
        return []

    # The time overlap is filtered in the database: lists ask this for every row.
    started = func.coalesce(Attempt.started_at, Attempt.ended_after, Attempt.ended_by)
    ended = func.coalesce(Attempt.ended_by, utc_now())
    opposite = (
        Attempt.observed_job_id.is_(None)
        if attempt.observed_job_id is not None
        else Attempt.observed_job_id.is_not(None)
    )
    others = session.scalars(
        select(Attempt).where(
            opposite,
            started <= times[1],
            ended >= times[0],
            Attempt.id != attempt.id,
            Attempt.merged_into_id.is_(None),
            Attempt.origin != AttemptOrigin.IMPORTED,
            or_(Attempt.printer_id == attempt.printer_id, Attempt.printer_id.is_(None))
            if attempt.printer_id is not None
            else Attempt.id.is_not(None),
        )
    )

    return [other.id for other in others if may_be_one_print(attempt, other)]
