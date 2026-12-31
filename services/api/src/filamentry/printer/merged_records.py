"""Which merged records a print is reported with, so that the owner's answers about them count.

At a weighing the owner can say that a print hadn't started yet. That answer is about one record.
When the printer started the print again, it is only about a later part of it: the first part had
used filament by then. So ``spools`` is told which records are such parts.
"""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.printer.contracts import AttemptOrigin
from filamentry.printer.models import Attempt


def merged_into(session: Session, attempt_id: UUID) -> Sequence[Attempt]:
    """Every record that is part of this print, also through another one that was merged itself."""
    merged = (
        select(Attempt.id).where(Attempt.merged_into_id == attempt_id).cte("merged", recursive=True)
    )
    merged = merged.union(select(Attempt.id).where(Attempt.merged_into_id == merged.c.id))

    return session.scalars(
        select(Attempt).where(Attempt.id.in_(select(merged.c.id))).order_by(Attempt.id)
    ).all()


def later_part_ids(attempt: Attempt, merged: Sequence[Attempt]) -> tuple[UUID, ...]:
    """The records that began when this print had been going on already.

    Of two prints that the printer reported, the first one always stays in a merge. So every other
    one is a later part. A record logged by hand is a second one of the part that it was merged
    into, or of the whole print when it began before the second part.
    """
    if attempt.origin != AttemptOrigin.OBSERVED:
        return ()

    observed = [one for one in merged if one.origin == AttemptOrigin.OBSERVED]
    starts = [one.started_at for one in observed if one.started_at is not None]

    if not starts:
        return ()

    second_part_began = min(starts)
    later = {one.id for one in observed}
    by_hand = [one for one in merged if one.id not in later]
    # Merged into the whole print, so its own start has to say it.
    later |= {
        one.id
        for one in by_hand
        if one.merged_into_id == attempt.id
        and (one.started_at is None or one.started_at >= second_part_began)
    }

    # Then those that were merged into one of these. Each round finds those of the round before.
    while found := {
        one.id for one in by_hand if one.id not in later and one.merged_into_id in later
    }:
        later |= found

    return tuple(sorted(later))
