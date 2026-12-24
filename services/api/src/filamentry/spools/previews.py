"""What is free on the spools, also as if a print had been confirmed."""

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.spools import settlements
from filamentry.spools.books import load_books
from filamentry.spools.contracts import Settlement
from filamentry.spools.free_filament_types import FreeFilament
from filamentry.spools.models import Spool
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
            settlements.settle_now(session, OWNER, replace(settlement, record_event=False))

        return _free(session, wanted, demo_now)


def _free(
    session: Session, spool_ids: set[UUID], demo_now: datetime | None
) -> dict[UUID, FreeFilament]:
    books = load_books(session, spool_ids, demo_now=demo_now)

    return {spool_id: book.free for spool_id, book in books.items()}
