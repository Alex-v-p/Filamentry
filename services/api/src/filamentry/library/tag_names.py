"""Tags themselves: listing, making, renaming, merging and deleting."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.library.contracts import SavedChange, TagOverview


def list_tags(session: Session) -> TagOverview:
    raise NotImplementedError


def create_tag(session: Session, actor: Actor, name: str) -> SavedChange:
    raise NotImplementedError


def rename_tag(
    session: Session, actor: Actor, tag_id: UUID, name: str, *, version: int
) -> SavedChange:
    raise NotImplementedError


def merge_tags(session: Session, actor: Actor, tag_id: UUID, into_id: UUID) -> SavedChange:
    raise NotImplementedError


def delete_tag(session: Session, actor: Actor, tag_id: UUID) -> SavedChange:
    raise NotImplementedError
