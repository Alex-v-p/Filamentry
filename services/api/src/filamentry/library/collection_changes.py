"""Collections themselves: listing, making, renaming, merging and deleting."""

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.library import history_names_text
from filamentry.library.contracts import CollectionInfo, SavedChange
from filamentry.library.memberships import join, mark_used
from filamentry.library.models import Collection, CollectionMember, Model
from filamentry.library.records import (
    check_all_locked,
    collection_item,
    lock_models,
    log,
    model_item,
)
from filamentry.library.saved_searches import replace_in_searches, searches_with
from filamentry.library.text import clean_label, fold
from filamentry.library.traits import NAME_ORDER
from filamentry.library.undo_rows import COLLECTION_ROWS, rows_of
from filamentry.library.undo_values import (
    collection_itself,
    collection_unused,
    collection_value,
    is_there,
    saved_search_value,
)


def list_collections(session: Session) -> list[CollectionInfo]:
    """A to Z. Archived models aren't counted."""
    rows = session.execute(
        select(Collection, func.count(Model.id))
        .outerjoin(CollectionMember, CollectionMember.collection_id == Collection.id)
        .outerjoin(Model, (Model.id == CollectionMember.model_id) & Model.archived_at.is_(None))
        .group_by(Collection.id)
        .order_by(Collection.name.collate(NAME_ORDER), Collection.id)
        .execution_options(populate_existing=True)
    )

    return [
        CollectionInfo(row.id, row.name, row.version, count, row.last_used_at)
        for row, count in rows
    ]


def mark_collection_opened(session: Session, collection_id: UUID) -> None:
    _get(session, collection_id)
    mark_used(session, collection_id)


def create_collection(session: Session, actor: Actor, name: str) -> SavedChange:
    name = clean_label(name, "A collection name")
    _check_name_is_free(session, name, None)
    collection_id = new_id()
    before = rows_of(session, collections=[collection_id])
    collection = Collection(id=collection_id, name=name, key=fold(name))
    session.add(collection)
    session.flush()
    item = collection_item(collection)
    words = history_names_text.named_added(item)
    event_id = log(
        session,
        actor,
        "collection.added",
        item,
        words.sentence,
        words.detail,
        models=[],
        before=before,
        changes={"name": change(None, name)},
        changed_values=[collection_itself(collection_id)],
        undo_also_needs=[collection_unused(collection_id)],
    )

    return SavedChange(collection_id, event_id)


def rename_collection(
    session: Session, actor: Actor, collection_id: UUID, name: str, *, version: int
) -> SavedChange:
    """A name that another collection has is refused; the page then offers to merge them."""
    name = clean_label(name, "A collection name")
    models = _lock_members(session, [collection_id])
    collection = _get(session, collection_id, lock=True)
    collection.check_version(version)

    if collection.name == name:
        return SavedChange(collection_id)

    _check_name_is_free(session, name, collection_id)
    before = rows_of(session, collections=[collection_id])
    old_name = collection.name
    collection.name = name
    collection.key = fold(name)
    item = collection_item(collection)
    words = history_names_text.named_renamed(item, old_name)
    event_id = log(
        session,
        actor,
        "collection.renamed",
        item,
        words.sentence,
        words.detail,
        models=[model_item(model) for model in models],
        before=before,
        changes={"name": change(old_name, name)},
        changed_values=[collection_itself(collection_id)],
    )

    return SavedChange(collection_id, event_id, len(models))


def merge_collections(
    session: Session, actor: Actor, collection_id: UUID, into_id: UUID
) -> SavedChange:
    """Every model of the first goes into the other one, which keeps its name."""
    if collection_id == into_id:
        raise ConflictError("Pick another collection to merge into.", code="same_name")

    models = _lock_members(session, [collection_id])
    # Both in one order, so that two merges can't wait for each other.
    locked = {one: _get(session, one, lock=True) for one in sorted((collection_id, into_id))}
    _check_members_locked(session, collection_id, models)
    collection, into = locked[collection_id], locked[into_id]
    search_ids = searches_with(session, collection_id)
    before = rows_of(
        session,
        [model.id for model in models],
        tables=COLLECTION_ROWS,
        collections=[collection_id],
        saved_searches=search_ids,
    )
    item, into_item = collection_item(collection), collection_item(into)

    for model in models:
        join(session, model.id, into)
        # An edit form that was open before this would otherwise undo it.
        model.updated_at = utc_now()

    replace_in_searches(session, search_ids, collection_id, into_id, into.name)
    _remove(session, collection)
    words = history_names_text.named_merged(item, into_item, len(models))
    event_id = log(
        session,
        actor,
        "collection.merged",
        into_item,
        words.sentence,
        words.detail,
        models=[model_item(model) for model in models],
        before=before,
        items=[item, into_item],
        changed_values=[
            collection_itself(collection_id),
            *[
                collection_value(model.id, one)
                for model in models
                for one in (collection_id, into_id)
            ],
            *[saved_search_value(search_id) for search_id in search_ids],
        ],
        undo_also_needs=[is_there(into_id)],
        ends_undo={
            is_there(collection_id): CHANGED_SINCE,
            **({collection_unused(into_id): CHANGED_SINCE} if models else {}),
        },
    )

    return SavedChange(into_id, event_id, len(models))


def delete_collection(session: Session, actor: Actor, collection_id: UUID) -> SavedChange:
    """The models stay. A saved search that uses it says that the filter is gone."""
    models = _lock_members(session, [collection_id])
    collection = _get(session, collection_id, lock=True)
    _check_members_locked(session, collection_id, models)
    before = rows_of(
        session,
        [model.id for model in models],
        tables=COLLECTION_ROWS,
        collections=[collection_id],
    )
    item = collection_item(collection)

    for model in models:
        model.updated_at = utc_now()

    _remove(session, collection)
    words = history_names_text.named_deleted(item, len(models))
    event_id = log(
        session,
        actor,
        "collection.deleted",
        item,
        words.sentence,
        words.detail,
        models=[model_item(model) for model in models],
        before=before,
        changed_values=[
            collection_itself(collection_id),
            *[collection_value(model.id, collection_id) for model in models],
        ],
        ends_undo={is_there(collection_id): CHANGED_SINCE},
    )

    return SavedChange(collection_id, event_id, len(models))


# --- Helpers ------------------------------------------------------------------------------------


def _get(session: Session, collection_id: UUID, *, lock: bool = False) -> Collection:
    if lock:
        session.flush()

    collection = session.get(
        Collection, collection_id, with_for_update=lock, populate_existing=lock
    )

    if collection is None:
        raise NotFoundError("This collection doesn't exist any more.")

    return collection


def _lock_members(session: Session, collection_ids: Sequence[UUID]) -> list[Model]:
    """The models in it, also archived ones, locked before the collection itself."""
    members = select(CollectionMember.model_id).where(
        CollectionMember.collection_id.in_(collection_ids)
    )

    return list(lock_models(session, session.scalars(members)).values())


def _check_members_locked(session: Session, collection_id: UUID, models: Sequence[Model]) -> None:
    members = session.scalars(
        select(CollectionMember.model_id).where(CollectionMember.collection_id == collection_id)
    )
    check_all_locked({model.id: model for model in models}, members)


def _check_name_is_free(session: Session, name: str, own_id: UUID | None) -> None:
    other = session.scalar(
        select(Collection).where(Collection.key == fold(name), Collection.id != own_id)
    )

    if other is not None:
        raise ConflictError(
            f"There is already a collection “{other.name}”.",
            code="name_taken",
            context={"id": str(other.id), "name": other.name, "version": other.version},
        )


def _remove(session: Session, collection: Collection) -> None:
    for member in session.scalars(
        select(CollectionMember).where(CollectionMember.collection_id == collection.id)
    ):
        session.delete(member)

    session.flush()
    session.delete(collection)
    session.flush()
