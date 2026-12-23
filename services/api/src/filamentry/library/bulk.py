"""One change of several models. It is one entry, found from every model that it changed."""

from collections.abc import Mapping, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import InvalidInputError
from filamentry.library import history_text
from filamentry.library.history_text import FieldChange, Words
from filamentry.library.memberships import (
    collections_of,
    join_collection,
    leave_collection,
    not_in,
)
from filamentry.library.models import Collection, Model
from filamentry.library.records import collection_item, get_model, log, model_item
from filamentry.library.tag_history import TagsChange, log_turned_down
from filamentry.library.tags import apply_tags
from filamentry.library.undo_values import collection_value, tag_value


def _lock_models(session: Session, model_ids: Sequence[UUID]) -> list[Model]:
    if not model_ids:
        raise InvalidInputError("Pick at least one model.")

    # A fixed order, so two bulk changes cannot wait for each other.
    return [get_model(session, model_id, lock=True) for model_id in sorted(set(model_ids))]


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


def bulk_tags(
    session: Session,
    actor: Actor,
    model_ids: Sequence[UUID],
    add: Sequence[str],
    remove: Sequence[str],
) -> int:
    """Adds and removes tags on several models. Returns how many models were addressed."""
    models = _lock_models(session, model_ids)
    changed: list[tuple[LinkedItem, TagsChange]] = []

    for model in models:
        tags_change = apply_tags(session, model, add, remove)

        if tags_change is None:
            continue

        log_turned_down(session, actor, model, tags_change)

        if tags_change.added or tags_change.removed:
            changed.append((model_item(model), tags_change))

    if changed:
        _log_tags(session, actor, changed)

    return len(models)


def _log_tags(
    session: Session, actor: Actor, changed: Sequence[tuple[LinkedItem, TagsChange]]
) -> None:
    models = [model for model, _ in changed]
    # What really changed on at least one model, each once.
    added = sorted({tag.label for _, tags in changed for tag in tags.added})
    removed = sorted({tag.label for _, tags in changed for tag in tags.removed})
    in_model = {model.id: tags.words(model) for model, tags in changed}

    if len(models) == 1:
        words = in_model[models[0].id]
    else:
        words = history_text.tags_of_several_changed(models, added, removed, in_model)

    log(
        session,
        actor,
        "models.tagged",
        models[0] if len(models) == 1 else None,
        words.sentence,
        words.detail,
        in_model=words.in_model,
        models=models,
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
    )


def bulk_collections(
    session: Session,
    actor: Actor,
    model_ids: Sequence[UUID],
    add: Sequence[str],
    remove: Sequence[str],
) -> int:
    models = _lock_models(session, model_ids)
    changed: list[tuple[LinkedItem, _Membership]] = []

    for model in models:
        before = collections_of(session, model.id)

        for name in add:
            join_collection(session, model.id, name)

        for name in remove:
            leave_collection(session, model.id, name)

        membership = _Membership(before, collections_of(session, model.id))

        if membership.added or membership.removed:
            # An edit form that was open before this would otherwise undo it.
            model.updated_at = utc_now()
            changed.append((model_item(model), membership))

    if changed:
        _log_collections(session, actor, changed)

    return len(models)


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


def _log_collections(
    session: Session, actor: Actor, changed: Sequence[tuple[LinkedItem, _Membership]]
) -> None:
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

    log(
        session,
        actor,
        "models.collected",
        models[0] if len(models) == 1 else None,
        words.sentence,
        words.detail,
        in_model=words.in_model,
        models=models,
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
    )
