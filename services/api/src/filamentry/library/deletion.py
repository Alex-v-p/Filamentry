"""Deleting an archived model for good."""

from collections.abc import Collection
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.library.contracts import DeletionPreview


def deletion_preview(
    session: Session, model_id: UUID, *, still_used: Collection[UUID] = ()
) -> DeletionPreview:
    raise NotImplementedError


def delete_model(
    session: Session, actor: Actor, model_id: UUID, *, still_used: Collection[UUID] = ()
) -> None:
    raise NotImplementedError
