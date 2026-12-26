"""Undoing "Add to library": the new model goes again, while nothing else changed it."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor


def state_of_new_model(session: Session, model_id: UUID) -> str:
    """A fingerprint of everything the library knows about the model."""
    raise NotImplementedError


def take_back_new_model(
    session: Session, actor: Actor, model_id: UUID, *, known_state: str
) -> None:
    """Refused with 409 ``changed_since_added`` when the state isn't ``known_state`` any more."""
    raise NotImplementedError
