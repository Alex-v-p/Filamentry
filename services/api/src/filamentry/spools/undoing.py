"""Undoing what this module wrote in the history, and putting it back."""

from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.spools.history_contracts import UndoOutcome


def preview_undo(
    session: Session, event_id: UUID, *, demo_now: datetime | None = None
) -> UndoOutcome:
    """What undoing this entry would do, or the refusal. Writes nothing."""
    raise NotImplementedError


def undo(
    session: Session, actor: Actor, event_id: UUID, *, demo_now: datetime | None = None
) -> UndoOutcome:
    """Undoes an entry of this module. Undoing an undo puts it back.

    An undo counts from the moment of what it takes back, so a newer weighing stays as it is.
    """
    raise NotImplementedError
