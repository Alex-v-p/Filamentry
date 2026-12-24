"""What is free on the spools, also as if a print had been confirmed."""

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.spools import settlements
from filamentry.spools.attempts import active_lines, lock_attempt
from filamentry.spools.books import load_books
from filamentry.spools.contracts import Settlement
from filamentry.spools.free_filament_types import FreeFilament
from filamentry.spools.models import Spool
from filamentry.spools.run_links import lock_for_settlements
from filamentry.spools.savepoints import leaving_nothing


def free_filament(
    session: Session,
    spool_ids: Iterable[UUID] | None = None,
    *,
    if_settled: Sequence[Settlement] = (),
    demo_now: datetime | None = None,
) -> dict[UUID, FreeFilament]:
    """What is on each spool, what holds it and what is free, by the one rule.

    ``spool_ids`` None: every spool in use. ``if_settled`` answers as if these had been saved, one
    after the other, and leaves nothing behind; it raises what saving would raise. ``demo_now`` is
    the clock of the recorded demo. Without it, sample spools never have an old reading.
    """
    if spool_ids is None:
        spool_ids = session.scalars(select(Spool.id).where(Spool.retired_at.is_(None))).all()

    wanted = set(spool_ids)

    if not if_settled:
        return _free(session, wanted, demo_now)

    with leaving_nothing(session):
        for settlement in if_settled:
            settlements.check_lines(settlement.lines)

        _lock_all(session, if_settled)

        for settlement in if_settled:
            settlements.settle_now(session, OWNER, replace(settlement, record_event=False))

        return _free(session, wanted, demo_now)


def _lock_all(session: Session, if_settled: Sequence[Settlement]) -> None:
    """All prints, then all plan runs, then all spools: the same order as everywhere."""
    attempts = [
        lock_attempt(session, attempt_id)
        for attempt_id in sorted({settlement.attempt_id for settlement in if_settled})
    ]
    runs = {settlement.planned_run_id for settlement in if_settled}
    runs |= {attempt.planned_run_id for attempt in attempts}
    used = {line.spool_id for settlement in if_settled for line in settlement.lines}
    # What a correction puts back.
    used |= {
        line.spool_id for attempt in attempts for line in active_lines(session, attempt.attempt_id)
    }

    lock_for_settlements(
        session,
        [run_id for run_id in runs if run_id is not None],
        [spool_id for spool_id in used if spool_id is not None],
    )


def _free(
    session: Session, spool_ids: set[UUID], demo_now: datetime | None
) -> dict[UUID, FreeFilament]:
    books = load_books(session, spool_ids, demo_now=demo_now)

    return {spool_id: book.free for spool_id, book in books.items()}
