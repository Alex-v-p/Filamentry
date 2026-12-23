"""Collections themselves: listing, making, renaming, merging and deleting."""

from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.library.contracts import CollectionInfo, SavedChange


def list_collections(session: Session) -> list[CollectionInfo]:
    raise NotImplementedError


def create_collection(session: Session, actor: Actor, name: str) -> SavedChange:
    raise NotImplementedError


def rename_collection(
    session: Session, actor: Actor, collection_id: UUID, name: str, *, version: int
) -> SavedChange:
    raise NotImplementedError


def merge_collections(
    session: Session, actor: Actor, collection_id: UUID, into_id: UUID
) -> SavedChange:
    raise NotImplementedError


def delete_collection(session: Session, actor: Actor, collection_id: UUID) -> SavedChange:
    raise NotImplementedError


def mark_collection_opened(session: Session, collection_id: UUID) -> None:
    raise NotImplementedError
