"""One change of several models. It is one entry, found from every model that it changed.

Each model has its own result, so one that is gone or full doesn't stop the others.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import DomainError, InvalidInputError, NotFoundError
from filamentry.library import history_text
from filamentry.library.catalogue import mark_archived, mark_favourite
from filamentry.library.contracts import BulkItem, BulkResult, Refusal
from filamentry.library.history_text import FieldChange, Words
from filamentry.library.memberships import collections_of, join, leave, not_in
from filamentry.library.models import Collection, Model
from filamentry.library.records import collection_item, lock_models, log, model_item
from filamentry.library.tag_history import TagsChange, log_turned_down
from filamentry.library.tags import apply_tags
from filamentry.library.undo_rows import COLLECTION_ROWS, MODEL_ROWS, TAG_ROWS, Rows, rows_of
from filamentry.library.undo_values import (
    collection_unused,
    collection_value,
    model_value,
    tag_unused,
    tag_value,
)

_GONE = Refusal(NotFoundError.code, "It was deleted meanwhile.")
_ARCHIVED = Refusal("model_archived", "It was archived meanwhile.")


def _each[T](
    session: Session,
    model_ids: Sequence[UUID],
    models: Mapping[UUID, Model],
    make: Callable[[Model], T | None],
    *,
    also_archived: bool = False,
) -> tuple[list[BulkItem], list[tuple[Model, T]]]:
    """Makes the change on each model by itself. ``make`` returns None when it already was so."""
    items = []
    changed = []

    for model_id in dict.fromkeys(model_ids):
        model = models.get(model_id)
        refusal = None

        if model is None:
            items.append(BulkItem(model_id, None, _GONE))
            continue

        if model.archived_at is not None and not also_archived:
            items.append(BulkItem(model_id, model.name, _ARCHIVED))
            continue

        try:
            with session.begin_nested():
                made = make(model)

            if made is not None:
                changed.append((model, made))
        except DomainError as error:
            refusal = Refusal(error.code, error.detail)

        items.append(BulkItem(model_id, model.name, refusal))

    return items, changed


def _result(
    items: Sequence[BulkItem], changed: Sequence[LinkedItem], event_id: UUID | None
) -> BulkResult:
    changed_ids = {model.id for model in changed}

    return BulkResult(
        tuple(replace(item, changed=item.model_id in changed_ids) for item in items), event_id
    )


def _lock(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, Model]:
    if not model_ids:
        raise InvalidInputError("Pick at least one model.")

    return lock_models(session, model_ids)


def _changes(field: str, values: Mapping[UUID, tuple[list[str], list[str]]]) -> dict[str, Any]:
    """The old and new values of one model as its own edit has them; of several by model ID."""
    if len(values) == 1:
        ((old, new),) = values.values()

        return {field: change(old, new)}

    return {
        field: change(
            {str(model_id): old for model_id, (old, _) in values.items()},
            {str(model_id): new for model_id, (_, new) in values.items()},
        )
    }


# --- Tags ---------------------------------------------------------------------------------------


def bulk_tags(
    session: Session,
    actor: Actor,
    model_ids: Sequence[UUID],
    add: Sequence[str],
    remove: Sequence[str],
) -> BulkResult:
    """Adds and removes tags one by one, so tags that weren't named stay as they are."""
    models = _lock(session, model_ids)
    before = rows_of(session, models, tables=TAG_ROWS)
    items, changed = _each(
        session, model_ids, models, lambda model: apply_tags(session, model, add, remove)
    )

    for model, tags_change in changed:
        log_turned_down(session, actor, model, tags_change)

    visible = [
        (model_item(model), tags_change)
        for model, tags_change in changed
        if tags_change.added or tags_change.removed
    ]

    event_id = _log_tags(session, actor, visible, before) if visible else None

    return _result(items, [model for model, _ in visible], event_id)


def _log_tags(
    session: Session,
    actor: Actor,
    changed: Sequence[tuple[LinkedItem, TagsChange]],
    before: Rows,
) -> UUID:
    models = [model for model, _ in changed]
    # What really changed on at least one model, each once.
    added = sorted({tag.label for _, tags in changed for tag in tags.added})
    removed = sorted({tag.label for _, tags in changed for tag in tags.removed})
    in_model = {model.id: tags.words(model) for model, tags in changed}

    if len(models) == 1:
        words = in_model[models[0].id]
    else:
        words = history_text.tags_of_several_changed(models, added, removed, in_model)

    return log(
        session,
        actor,
        "models.tagged",
        models[0] if len(models) == 1 else None,
        words.sentence,
        words.detail,
        in_model=words.in_model,
        models=models,
        before=before,
        changes=_changes(
            "tags",
            {model.id: (list(tags.old_labels), list(tags.new_labels)) for model, tags in changed},
        ),
        facts={
            "added": added,
            "removed": removed,
            "models": {str(model.id): tags.facts() for model, tags in changed},
        },
        changed_values=[
            tag_value(model.id, tag.label)
            for model, tags in changed
            for tag in (*tags.added, *tags.removed)
        ],
        ends_undo={tag_unused(label): CHANGED_SINCE for label in added},
    )


# --- Collections --------------------------------------------------------------------------------


class _Membership:
    """The collections of one model, before and after."""

    def __init__(self, before: Sequence[Collection], after: Sequence[Collection]) -> None:
        self.old_names = [collection.name for collection in before]
        self.new_names = [collection.name for collection in after]
        self.added = not_in(after, before)
        self.removed = not_in(before, after)

    def words(self, model: LinkedItem) -> Words:
        return history_text.collections_changed(
            model,
            [collection_item(collection) for collection in self.added],
            [collection_item(collection) for collection in self.removed],
            FieldChange(
                "collections",
                ", ".join(self.old_names) or None,
                ", ".join(self.new_names) or None,
            ),
        )


def bulk_collections(
    session: Session,
    actor: Actor,
    model_ids: Sequence[UUID],
    add: Sequence[UUID],
    remove: Sequence[UUID],
) -> BulkResult:
    """Collections by ID. One that was deleted meanwhile refuses the whole request."""
    models = _lock(session, model_ids)
    collections = _lock_collections(session, [*add, *remove])
    before = rows_of(session, models, tables=COLLECTION_ROWS)

    def make(model: Model) -> _Membership | None:
        old = collections_of(session, model.id)

        for collection_id in add:
            join(session, model.id, collections[collection_id])

        for collection_id in remove:
            leave(session, model.id, collections[collection_id])

        membership = _Membership(old, collections_of(session, model.id))

        if not membership.added and not membership.removed:
            return None

        # An edit form that was open before this would otherwise undo it.
        model.updated_at = utc_now()

        return membership

    items, changed = _each(session, model_ids, models, make)
    named = [(model_item(model), membership) for model, membership in changed]

    event_id = _log_collections(session, actor, named, before) if named else None

    return _result(items, [model for model, _ in named], event_id)


def _lock_collections(session: Session, wanted: Sequence[UUID]) -> dict[UUID, Collection]:
    found = {
        collection.id: collection
        for collection in session.scalars(
            select(Collection)
            .where(Collection.id.in_(wanted))
            .order_by(Collection.id)
            .with_for_update(read=True)
        )
    }

    if len(found) != len(set(wanted)):
        raise NotFoundError("This collection doesn't exist any more.")

    return found


def _log_collections(
    session: Session,
    actor: Actor,
    changed: Sequence[tuple[LinkedItem, _Membership]],
    before: Rows,
) -> UUID:
    models = [model for model, _ in changed]
    added = {one.id: collection_item(one) for _, member in changed for one in member.added}
    removed = {one.id: collection_item(one) for _, member in changed for one in member.removed}
    in_model = {model.id: member.words(model) for model, member in changed}

    if len(models) == 1:
        words = in_model[models[0].id]
    else:
        words = history_text.collections_of_several_changed(
            models, list(added.values()), list(removed.values()), in_model
        )

    return log(
        session,
        actor,
        "models.collected",
        models[0] if len(models) == 1 else None,
        words.sentence,
        words.detail,
        in_model=words.in_model,
        models=models,
        before=before,
        items=[*added.values(), *removed.values()],
        changes=_changes(
            "collections",
            {model.id: (member.old_names, member.new_names) for model, member in changed},
        ),
        facts={
            "added": [item.name for item in added.values()],
            "removed": [item.name for item in removed.values()],
        },
        changed_values=[
            collection_value(model.id, collection.id)
            for model, member in changed
            for collection in (*member.added, *member.removed)
        ],
        ends_undo={collection_unused(one): CHANGED_SINCE for one in added},
    )


# --- Favourites and the archive -----------------------------------------------------------------


def bulk_favourites(
    session: Session, actor: Actor, model_ids: Sequence[UUID], favourite: bool
) -> BulkResult:
    models = _lock(session, model_ids)
    before = rows_of(session, models, tables=MODEL_ROWS)
    items, changed = _each(
        session,
        model_ids,
        models,
        lambda model: mark_favourite(session, model, favourite) or None,
    )

    if not changed:
        return BulkResult(tuple(items))

    named = [model_item(model) for model, _ in changed]
    is_one = len(named) == 1
    words = (
        history_text.model_favourited(named[0], favourite)
        if is_one
        else history_text.models_favourited(named, favourite)
    )
    event_id = log(
        session,
        actor,
        "models.favourited" if favourite else "models.unfavourited",
        named[0] if is_one else None,
        words.sentence,
        words.detail,
        in_model=words.in_model,
        models=named,
        before=before,
        changes={"favourite": change(not favourite, favourite)},
        changed_values=[model_value(model.id, "favourite") for model in named],
    )

    return _result(items, named, event_id)


def bulk_archive(
    session: Session, actor: Actor, model_ids: Sequence[UUID], archived: bool
) -> BulkResult:
    """Archives models or puts them back.

    Whether each may be archived now depends on plans and prints, which the caller has to check
    before: it leaves those out here.
    """
    models = _lock(session, model_ids)
    before = rows_of(session, models, tables=MODEL_ROWS)
    items, changed = _each(
        session,
        model_ids,
        models,
        lambda model: mark_archived(model, archived) or None,
        also_archived=True,
    )

    if not changed:
        return BulkResult(tuple(items))

    named = [model_item(model) for model, _ in changed]
    is_one = len(named) == 1
    words = (
        history_text.model_archived(named[0], archived)
        if is_one
        else history_text.models_archived(named, archived)
    )
    event_id = log(
        session,
        actor,
        "models.archived" if archived else "models.restored",
        named[0] if is_one else None,
        words.sentence,
        words.detail,
        in_model=words.in_model,
        models=named,
        before=before,
        changes={"archived": change(not archived, archived)},
        changed_values=[model_value(model.id, "archived") for model in named],
    )

    return _result(items, named, event_id)
