"""Which collections a model is in."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.library.models import Collection, CollectionMember
from filamentry.library.text import clean_label, fold


def _get_or_create(session: Session, name: str) -> Collection:
    name = clean_label(name, "A collection name")
    session.execute(
        insert(Collection)
        .values(id=new_id(), name=name, key=fold(name), created_at=utc_now())
        .on_conflict_do_nothing(index_elements=[Collection.key])
    )

    return session.scalars(select(Collection).where(Collection.key == fold(name))).one()


def join_collection(session: Session, model_id: UUID, name: str) -> Collection | None:
    """The collection, or None when the model was in it already."""
    collection = _get_or_create(session, name)
    joined = session.execute(
        insert(CollectionMember)
        .values(collection_id=collection.id, model_id=model_id)
        .on_conflict_do_nothing()
        .returning(CollectionMember.model_id)
    ).scalar_one_or_none()

    return collection if joined is not None else None


def leave_collection(session: Session, model_id: UUID, name: str) -> Collection | None:
    """The collection, or None when the model was not in it."""
    collection = session.scalar(select(Collection).where(Collection.key == fold(name)))

    if collection is None:
        return None

    left = session.execute(
        delete(CollectionMember)
        .where(
            CollectionMember.model_id == model_id,
            CollectionMember.collection_id == collection.id,
        )
        .returning(CollectionMember.model_id)
    ).scalar_one_or_none()

    return collection if left is not None else None


def collections_of(session: Session, model_id: UUID) -> list[Collection]:
    return list(
        session.scalars(
            select(Collection)
            .join(CollectionMember, CollectionMember.collection_id == Collection.id)
            .where(CollectionMember.model_id == model_id)
            .order_by(Collection.key)
        )
    )


def collection_names(session: Session, model_id: UUID) -> list[str]:
    return [collection.name for collection in collections_of(session, model_id)]


def list_collection_names(session: Session) -> list[str]:
    return list(session.scalars(select(Collection.name).order_by(Collection.key)))


def not_in(some: Sequence[Collection], others: Sequence[Collection]) -> list[Collection]:
    """What an entry says was added or removed: the difference between before and after."""
    known = {collection.id for collection in others}

    return [collection for collection in some if collection.id not in known]
