"""Files that are added on the page of a model: the same rules, with the model chosen already."""

from typing import BinaryIO
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.imports.receiving import HandedIn, LookedAt
from filamentry.imports.schemas_adding import (
    DraftChangeIn,
    ModelDraftOut,
    NewModelDraftIn,
    SavedDraftOut,
    SaveModelDraftIn,
)


def create(session: Session, new: NewModelDraftIn) -> UUID:
    raise NotImplementedError


def show(session: Session, draft_id: UUID) -> ModelDraftOut:
    raise NotImplementedError


def add_file(session: Session, draft_id: UUID, stream: BinaryIO, found: LookedAt) -> HandedIn:
    raise NotImplementedError


def change(session: Session, draft_id: UUID, change: DraftChangeIn) -> None:
    raise NotImplementedError


def save(session: Session, actor: Actor, draft_id: UUID, choice: SaveModelDraftIn) -> SavedDraftOut:
    raise NotImplementedError


def drop(session: Session, draft_id: UUID) -> None:
    raise NotImplementedError
