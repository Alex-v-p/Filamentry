"""Adding a file that was read to the library, and taking that back."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.imports.schemas_adding import AddedOut


def add(
    session: Session, actor: Actor, import_id: UUID, *, version: int, outcome_key: str
) -> AddedOut:
    raise NotImplementedError


def take_back(session: Session, actor: Actor, import_id: UUID) -> None:
    raise NotImplementedError
