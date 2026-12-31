"""Which collections a model is in."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.library.made_by_loading import is_used_by_loading, note_collection
from filamentry.library.models import Collection, CollectionMember
from filamentry.library.text import clean_label, fold


def _get_or_create(session: Session, name: str) -> Collection:
    name = clean_label(name, "A collection name")
    inserted = session.execute(
        insert(Collection)
        .values(
            id=new_id(),
            name=name,
            key=fold(name),
            created_at=utc_now(),
            last_used_at=utc_now(),
            version=1,
        )
        .on_conflict_do_nothing(index_elements=[Collection.key])
        .returning(Collection.id)
    )
    note_collection(inserted.scalar_one_or_none())

    return session.scalars(select(Collection).where(Collection.key == fold(name))).one()


def join_collection(session: Session, model_id: UUID, name: str) -> Collection | None:
    """The collection, or None when the model was in it already."""
    return join(session, model_id, _get_or_create(session, name))


def join(session: Session, model_id: UUID, collection: Collection) -> Collection | None:
    joined = session.execute(
        insert(CollectionMember)
        .values(collection_id=collection.id, model_id=model_id)
        .on_conflict_do_nothing()
        .returning(CollectionMember.model_id)
    ).scalar_one_or_none()

    if joined is None:
        return None

    mark_used(session, collection.id)

    return collection


def leave_collection(session: Session, model_id: UUID, name: str) -> Collection | None:
    """The collection, or None when the model was not in it."""
    collection = session.scalar(select(Collection).where(Collection.key == fold(name)))

    return None if collection is None else leave(session, model_id, collection)


def leave(session: Session, model_id: UUID, collection: Collection) -> Collection | None:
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


def mark_used(session: Session, collection_id: UUID) -> None:
    """Opened, or a model added. It is no edit, so its version stays."""
    if is_used_by_loading(collection_id):
        return

    session.execute(
        update(Collection).where(Collection.id == collection_id).values(last_used_at=utc_now())
    )


def not_in(some: Sequence[Collection], others: Sequence[Collection]) -> list[Collection]:
    """What an entry says was added or removed: the difference between before and after."""
    known = {collection.id for collection in others}

    return [collection for collection in some if collection.id not in known]
