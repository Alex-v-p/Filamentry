"""Throwing files away before they are added, with an undo of 10 seconds."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.imports.schemas_adding import DiscardedOut


def discard(session: Session, actor: Actor, import_ids: Sequence[UUID]) -> DiscardedOut:
    raise NotImplementedError


def put_back(session: Session, import_ids: Sequence[UUID]) -> None:
    raise NotImplementedError
