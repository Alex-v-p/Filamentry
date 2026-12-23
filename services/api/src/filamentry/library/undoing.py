"""Undoing an entry of the library, and putting it back."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor


def undo(session: Session, actor: Actor, event_id: UUID) -> UUID:
    raise NotImplementedError
