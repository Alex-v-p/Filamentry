"""Models themselves: creating, editing, collections, favourites and archiving."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.library import history_text
from filamentry.library.contracts import CreatedModel, NewModel, PartKind
from filamentry.library.history_text import FieldChange
from filamentry.library.indexing import reindex
from filamentry.library.memberships import (
    collections_of,
    join_collection,
    leave_collection,
    not_in,
)
from filamentry.library.models import Alias, Model, Part
from filamentry.library.records import (
    collection_item,
    get_model,
    is_demo_being_loaded,
    log,
    model_item,
    with_own_words,
)
from filamentry.library.sources import save_link
from filamentry.library.tags import apply_tags
from filamentry.library.text import clean_label, fold, text_or_none
from filamentry.library.undo_values import collection_value, model_value


@dataclass(frozen=True)
class ModelDetails:
    """The values an edit replaces."""

    name: str
    description: str | None
    creator: str | None
    origin: str | None
    licence: str | None
    attribution: str | None
    notes: str | None


def alias_labels(session: Session, model_id: UUID) -> list[str]:
    return list(
        session.scalars(select(Alias.label).where(Alias.model_id == model_id).order_by(Alias.key))
    )


def _clean_aliases(labels: Sequence[str]) -> dict[str, str]:
    """Each name once, however it is written, by its key."""
    return {fold(label): clean_label(label, "An alias") for label in labels}


def _replace_aliases(session: Session, model_id: UUID, wanted: Mapping[str, str]) -> None:
    session.execute(delete(Alias).where(Alias.model_id == model_id))
    session.add_all(Alias(model_id=model_id, key=key, label=label) for key, label in wanted.items())


def is_empty(session: Session) -> bool:
    """Whether there is no model at all. An archived one counts as a model."""
    return session.scalar(select(Model.id).limit(1)) is None


def create_model(
    session: Session, actor: Actor, new: NewModel, *, record_event: bool = True
) -> CreatedModel:
    """Adds a model with its first part, so a simple model needs no further step.

    Its link, tags and collections belong to the same save, so to the same history entry.

    ``record_event`` False: it is one of several models of one step, and the caller writes one entry
    about all of them. When it turns out to be the only one: ``record_model_added``.
    """
    model = Model(
        is_demo=is_demo_being_loaded(),
        name=clean_label(new.name, "A model name"),
        description=text_or_none(new.description),
        creator=text_or_none(new.creator),
        origin=text_or_none(new.origin),
        licence=text_or_none(new.licence),
        attribution=text_or_none(new.attribution),
        notes=text_or_none(new.notes),
    )
    session.add(model)
    session.flush()
    part = Part(model_id=model.id, name=None, quantity=1, kind=PartKind.NEEDED, position=0)
    session.add(part)
    session.flush()
    _replace_aliases(session, model.id, _clean_aliases(new.aliases))

    for name in new.collections:
        join_collection(session, model.id, name)

    if new.source_url:
        save_link(session, model.id, new.source_url, None)

    tags = apply_tags(session, model, new.tags, remove=[])

    if record_event:
        _record_added(
            session,
            actor,
            model,
            file_name=new.file_name,
            url=new.source_url,
            tags=tags.new_labels if tags else (),
        )

    reindex(session, model.id)

    return CreatedModel(model_id=model.id, part_id=part.id)


def record_model_added(session: Session, actor: Actor, model_id: UUID, file_name: str) -> None:
    """The entry of a model that ``create_model`` made without one, from this file."""
    _record_added(session, actor, get_model(session, model_id), file_name=file_name)


def added_model_item(session: Session, actor: Actor, model_id: UUID, file_name: str) -> LinkedItem:
    """For an entry about several models that ``create_model`` made without one of their own.

    The history of the model itself then reads as if it was added alone.
    """
    item = model_item(get_model(session, model_id))
    words = history_text.model_added(item, file_name=file_name, has_link=False)

    return with_own_words(actor, item, words)


def _record_added(
    session: Session,
    actor: Actor,
    model: Model,
    *,
    file_name: str | None,
    url: str | None = None,
    tags: Sequence[str] = (),
) -> None:
    item = model_item(model)
    collections = collections_of(session, model.id)
    words = history_text.model_added(item, file_name=file_name, has_link=url is not None)
    log(
        session,
        actor,
        "model.added",
        item,
        words.sentence,
        words.detail,
        models=[item],
        items=[collection_item(collection) for collection in collections],
        facts={
            "tags": list(tags),
            "collections": [collection.name for collection in collections],
            "url": url,
        },
        can_undo=False,
    )


# What each field is called in the history, and how it reads when there is nothing in it.
_FIELD_WORDS = {
    "name": ("name", "none"),
    "description": ("description", "none"),
    "creator": ("maker", "unknown"),
    "origin": ("source", "unknown"),
    "licence": ("licence", "unknown"),
    "attribution": ("credit line", "none"),
    "notes": ("note", "none"),
    "aliases": ("other names", "none"),
    "collections": ("collections", "none"),
}


def _in_words(field: str, values: Mapping[str, Any]) -> FieldChange:
    def text(value: str | list[str] | None) -> str | None:
        return (", ".join(value) if isinstance(value, list) else value) or None

    name, absent = _FIELD_WORDS[field]

    return FieldChange(name, text(values["from"]), text(values["to"]), absent)


def _change_collections(session: Session, model_id: UUID, names: Sequence[str]) -> None:
    wanted = {fold(name) for name in names}

    for collection in collections_of(session, model_id):
        if collection.key not in wanted:
            leave_collection(session, model_id, collection.name)

    for name in names:
        join_collection(session, model_id, name)


def update_model(
    session: Session,
    actor: Actor,
    model_id: UUID,
    *,
    version: int,
    details: ModelDetails,
    aliases: Sequence[str],
    collections: Sequence[str],
) -> None:
    model = get_model(session, model_id, lock=True)
    model.check_version(version)
    changes: dict[str, dict[str, Any]] = {}
    values = {field: text_or_none(value) for field, value in asdict(details).items()}
    values["name"] = clean_label(details.name, "A model name")

    for field, value in values.items():
        before = text_or_none(getattr(model, field))

        if value != before:
            changes[field] = change(before, value)
            setattr(model, field, value)

    old_aliases = alias_labels(session, model.id)
    wanted_aliases = _clean_aliases(aliases)

    if sorted(wanted_aliases.values()) != sorted(old_aliases):
        _replace_aliases(session, model.id, wanted_aliases)
        changes["aliases"] = change(old_aliases, alias_labels(session, model.id))

    old_collections = collections_of(session, model.id)
    _change_collections(session, model.id, collections)
    new_collections = collections_of(session, model.id)
    joined = not_in(new_collections, old_collections)
    left = not_in(old_collections, new_collections)

    if joined or left:
        changes["collections"] = change(
            [collection.name for collection in old_collections],
            [collection.name for collection in new_collections],
        )

    if not changes:
        return

    # Aliases and collections live in other tables; the model's version still has to move.
    model.updated_at = utc_now()
    item = model_item(model)
    joined_items = [collection_item(collection) for collection in joined]
    left_items = [collection_item(collection) for collection in left]
    in_words = [_in_words(field, values) for field, values in changes.items()]

    if len(changes) > 1:
        words = history_text.model_details_changed(item, in_words)
    elif "name" in changes:
        words = history_text.model_renamed(item, changes["name"]["from"])
    elif "collections" in changes:
        words = history_text.collections_changed(item, joined_items, left_items, in_words[0])
    else:
        words = history_text.model_field_changed(item, in_words[0])

    log(
        session,
        actor,
        "model.updated",
        item,
        words.sentence,
        words.detail,
        in_model=words.in_model,
        models=[item],
        items=[*joined_items, *left_items],
        changes=changes,
        changed_values=[
            *[model_value(model.id, field) for field in changes if field != "collections"],
            *[collection_value(model.id, collection.id) for collection in (*joined, *left)],
        ],
    )
    reindex(session, model.id)


def set_description(
    session: Session, actor: Actor, model_id: UUID, description: str, *, based_on: str | None
) -> None:
    """Writes an accepted suggestion, unless the description it was based on has changed.

    Accepting it is one entry in the history, which the AI module writes: it knows the run.
    """
    model = get_model(session, model_id, lock=True)

    if model.description == description:
        return

    if model.description != based_on:
        raise ConflictError(
            "This changed after the suggestion was made. Look at the current value and ask again.",
            code="changed_since_suggested",
        )

    model.description = description
    reindex(session, model.id)


def _set_quietly(session: Session, model: Model, **values: object) -> None:
    """Changes a marker without making an open edit form of the model stale."""
    session.execute(
        update(Model).where(Model.id == model.id).values(updated_at=Model.updated_at, **values)
    )
    session.expire(model)


def set_favourite(session: Session, actor: Actor, model_id: UUID, favourite: bool) -> None:
    model = get_model(session, model_id, lock=True)

    if favourite == (model.favourited_at is not None):
        return

    item = model_item(model)
    _set_quietly(session, model, favourited_at=utc_now() if favourite else None)
    words = history_text.model_favourited(item, favourite)
    log(
        session,
        actor,
        "model.favourited" if favourite else "model.unfavourited",
        item,
        words.sentence,
        words.detail,
        models=[item],
        changes={"favourite": change(not favourite, favourite)},
        changed_values=[model_value(model_id, "favourite")],
    )


def mark_opened(session: Session, model_id: UUID, *, search_text: str | None = None) -> None:
    """For the recently opened list. Looking is not history."""
    _set_quietly(session, get_model(session, model_id), last_opened_at=utc_now())


def set_archived(session: Session, actor: Actor, model_id: UUID, archived: bool) -> None:
    """Hides or restores a model. Its files and history always stay."""
    model = get_model(session, model_id, lock=True)

    if archived == (model.archived_at is not None):
        return

    model.archived_at = utc_now() if archived else None
    item = model_item(model)
    words = history_text.model_archived(item, archived)
    log(
        session,
        actor,
        "model.archived" if archived else "model.restored",
        item,
        words.sentence,
        words.detail,
        in_model=words.in_model,
        models=[item],
        changes={"archived": change(not archived, archived)},
        changed_values=[model_value(model.id, "archived")],
    )
