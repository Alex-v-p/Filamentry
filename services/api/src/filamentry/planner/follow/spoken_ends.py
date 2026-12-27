"""When a print ends, as the owner said it for a print that the app can't see.

ASSUMPTION(print-end-table): no table has a column for this moment, so it is kept as a note about
that print, with the moment behind its ID. One note per print.
"""

from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from filamentry.planner.plan_models import SeenNoteRow

_NOTE = "print_ends"
_BETWEEN = "|"


def ends_said(session: Session, attempt_ids: Collection[UUID]) -> dict[UUID, datetime]:
    if not attempt_ids:
        return {}

    wanted = {str(one) for one in attempt_ids}
    found: dict[UUID, datetime] = {}

    for key in session.scalars(select(SeenNoteRow.key).where(SeenNoteRow.note == _NOTE)):
        attempt_id, moment = key.split(_BETWEEN)

        if attempt_id in wanted:
            found[UUID(attempt_id)] = datetime.fromisoformat(moment)

    return found


def keep_end(session: Session, attempt_id: UUID, ends_at: datetime | None) -> None:
    """In the place of the one said before. None takes it away."""
    session.execute(
        delete(SeenNoteRow).where(
            SeenNoteRow.note == _NOTE, SeenNoteRow.key.startswith(f"{attempt_id}{_BETWEEN}")
        )
    )

    if ends_at is not None:
        session.add(SeenNoteRow(note=_NOTE, key=f"{attempt_id}{_BETWEEN}{ends_at.isoformat()}"))

    session.flush()
