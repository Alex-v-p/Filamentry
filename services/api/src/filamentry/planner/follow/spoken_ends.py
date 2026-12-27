"""Moments of a print that the owner said, and that no print has a place for.

- When it ends, for a print that the app can't see.
- When it started on the clock of the recording, for a print of the owner's own while the recorded
  demo is on. The print itself has the real time (D5, criterion 66).

ASSUMPTION(print-moment-table): no table has a column for these, so each is kept as a note about
that print, with the moment behind its ID. One note per print and kind.
"""

from collections.abc import Collection
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from filamentry.planner.plan_models import SeenNoteRow


class SaidMoment(StrEnum):
    ENDS = "print_ends"
    STARTED = "print_started"


_BETWEEN = "|"


def moments_said(
    session: Session, kind: SaidMoment, attempt_ids: Collection[UUID]
) -> dict[UUID, datetime]:
    if not attempt_ids:
        return {}

    found: dict[UUID, datetime] = {}

    for key in session.scalars(select(SeenNoteRow.key).where(SeenNoteRow.note == kind)):
        stored_id, moment = key.split(_BETWEEN)
        attempt_id = UUID(stored_id)

        if attempt_id in attempt_ids:
            found[attempt_id] = datetime.fromisoformat(moment)

    return found


def keep_moment(
    session: Session, kind: SaidMoment, attempt_id: UUID, moment: datetime | None
) -> None:
    """In the place of the one said before. None takes it away."""
    session.execute(
        delete(SeenNoteRow).where(
            SeenNoteRow.note == kind, SeenNoteRow.key.startswith(f"{attempt_id}{_BETWEEN}")
        )
    )

    if moment is not None:
        session.add(SeenNoteRow(note=kind, key=f"{attempt_id}{_BETWEEN}{moment.isoformat()}"))

    session.flush()
