"""Which slots a print used, as the printer reported them while it ran.

A printer that only says which slot is active now can't name all slots of a print in several
colours at once, so they are noted one by one. Until the print ended there can be more.
"""

from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.printer.models import AttemptSlot


def note(session: Session, attempt_id: UUID, channels: Collection[int], at: datetime) -> None:
    """Call it for every observation of a running print. The same slot again only moves its last
    moment."""
    for channel in sorted(set(channels)):
        added = insert(AttemptSlot).values(
            attempt_id=attempt_id, channel=channel, first_seen_at=at, last_seen_at=at
        )
        session.execute(
            added.on_conflict_do_update(
                index_elements=[AttemptSlot.attempt_id, AttemptSlot.channel],
                set_={"last_seen_at": added.excluded.last_seen_at},
                where=AttemptSlot.last_seen_at < added.excluded.last_seen_at,
            )
        )


def noted(session: Session, attempt_id: UUID) -> list[int]:
    return list(
        session.scalars(
            select(AttemptSlot.channel)
            .where(AttemptSlot.attempt_id == attempt_id)
            .order_by(AttemptSlot.channel)
        )
    )
