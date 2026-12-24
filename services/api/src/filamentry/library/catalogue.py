"""Models themselves: creating, editing, collections, favourites and archiving."""

from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, Actor, LinkedItem
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError
from filamentry.core.ids import new_id
from filamentry.library import history_text
from filamentry.library.contracts import CreatedModel, NewModel, PartKind
from filamentry.library.indexing import reindex
from filamentry.library.memberships import (
    collections_of,
    join_collection,
    leave_collection,
    not_in,
)
from filamentry.library.models import Alias, Model, Part
from filamentry.library.recent_searches import remember_opened
from filamentry.library.records import (
    collection_item,
    get_model,
    is_demo_being_loaded,
    log,
    model_item,
    moment_of_change,
    with_own_words,
)
from filamentry.library.sources import save_link
from filamentry.library.tag_history import visible_labels
from filamentry.library.tags import apply_tags
from filamentry.library.text import clean_label, fold, text_or_none
from filamentry.library.undo_rows import MODEL_ROWS, rows_of, set_quietly
from filamentry.library.undo_values import (
    collection_unused,
    collection_value,
    model_value,
    tag_unused,
)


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


# As many as fit on a page about one model (D1, "Names").
MAX_NAMES = 50


def too_many_names() -> ConflictError:
    return ConflictError(
        f"A model has at most {MAX_NAMES} other names. Remove one first.", code="too_many_names"
    )


def alias_labels(session: Session, model_id: UUID) -> list[str]:
    return list(
        session.scalars(select(Alias.label).where(Alias.model_id == model_id).order_by(Alias.key))
    )


def _clean_aliases(labels: Sequence[str]) -> dict[str, str]:
    """Each name once, however it is written, by its key."""
    return {fold(label): clean_label(label, "An alias") for label in labels}


def _replace_aliases(session: Session, model_id: UUID, wanted: Mapping[str, str]) -> None:
    """A name that stays keeps its ID, because the page about names refers to it."""
    present = {
        alias.key: alias
        for alias in session.scalars(select(Alias).where(Alias.model_id == model_id))
    }

    for key, alias in present.items():
        if key not in wanted:
            session.delete(alias)

    for key, label in wanted.items():
        if key not in present:
            session.add(Alias(model_id=model_id, key=key, label=label))
        elif present[key].label != label:
            present[key].label = label

    session.flush()


def is_empty(session: Session) -> bool:
    """Whether there is no model at all. An archived one counts as a model."""
    return session.scalar(select(Model.id).limit(1)) is None


def create_model(
    session: Session,
    actor: Actor,
    new: NewModel,
    *,
    record_event: bool = True,
    demo_id: UUID | None = None,
) -> CreatedModel:
    """Adds a model with its first part, so a simple model needs no further step.

    Its link, tags and collections belong to the same save, so to the same history entry.

    ``record_event`` False: it is one of several models of one step, and the caller writes one entry
    about all of them. When it turns out to be the only one: ``record_model_added``.

    ``demo_id`` is the fixed ID of a sample model; only loading the demo gives it.
    """
    now = moment_of_change()
    model = Model(
        id=demo_id or new_id(),
        is_demo=is_demo_being_loaded(),
        created_at=now,
        updated_at=now,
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
        # A tag or collection that was made before can't be taken back while this model has it.
        ends_undo={
            **{tag_unused(tag): CHANGED_SINCE for tag in visible_labels(session, model.id)},
            **{collection_unused(collection.id): CHANGED_SINCE for collection in collections},
        },
        can_undo=False,
    )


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
) -> UUID | None:
    model = get_model(session, model_id, lock=True)
    model.check_version(version)
    before = rows_of(session, [model.id], tables=("model", "alias", "member"))
    changes: dict[str, dict[str, Any]] = {}
    values = {field: text_or_none(value) for field, value in asdict(details).items()}
    values["name"] = clean_label(details.name, "A model name")

    for field, value in values.items():
        old_value = text_or_none(getattr(model, field))

        if value != old_value:
            changes[field] = change(old_value, value)
            setattr(model, field, value)

    old_aliases = alias_labels(session, model.id)
    wanted_aliases = _clean_aliases(aliases)

    if len(wanted_aliases) > max(MAX_NAMES, len(old_aliases)):
        raise too_many_names()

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
        return None

    # Aliases and collections live in other tables; the model's version still has to move.
    model.updated_at = utc_now()
    item = model_item(model)
    joined_items = [collection_item(collection) for collection in joined]
    left_items = [collection_item(collection) for collection in left]
    in_words = [history_text.field_change(field, values) for field, values in changes.items()]

    if len(changes) > 1:
        words = history_text.model_details_changed(item, in_words)
    elif "name" in changes:
        words = history_text.model_renamed(item, changes["name"]["from"])
    elif "collections" in changes:
        words = history_text.collections_changed(item, joined_items, left_items, in_words[0])
    else:
        words = history_text.model_field_changed(item, in_words[0])

    event_id = log(
        session,
        actor,
        "model.updated",
        item,
        words.sentence,
        words.detail,
        in_model=words.in_model,
        models=[item],
        before=before,
        items=[*joined_items, *left_items],
        changes=changes,
        changed_values=[
            *[model_value(model.id, field) for field in changes if field != "collections"],
            *[collection_value(model.id, collection.id) for collection in (*joined, *left)],
        ],
        ends_undo={collection_unused(one.id): CHANGED_SINCE for one in joined},
    )
    reindex(session, model.id)

    return event_id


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


def set_favourite(session: Session, actor: Actor, model_id: UUID, favourite: bool) -> UUID | None:
    model = get_model(session, model_id, lock=True)
    before = rows_of(session, [model.id], tables=MODEL_ROWS)

    if not mark_favourite(session, model, favourite):
        return None

    item = model_item(model)
    words = history_text.model_favourited(item, favourite)

    return log(
        session,
        actor,
        "model.favourited" if favourite else "model.unfavourited",
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        changes={"favourite": change(not favourite, favourite)},
        changed_values=[model_value(model_id, "favourite")],
    )


def mark_favourite(session: Session, model: Model, favourite: bool) -> bool:
    """Whether it changed. Without history, and an open edit form of the model stays valid."""
    if favourite == (model.favourited_at is not None):
        return False

    set_quietly(session, model.id, favourited_at=moment_of_change() if favourite else None)

    return True


def mark_opened(session: Session, model_id: UUID, *, search_text: str | None = None) -> None:
    """For the recently opened list. Looking is not history.

    ``search_text`` are the words of the search whose results it was opened from.
    """
    set_quietly(session, get_model(session, model_id).id, last_opened_at=moment_of_change())

    if search_text is not None:
        remember_opened(session, search_text, model_id)


def set_archived(session: Session, actor: Actor, model_id: UUID, archived: bool) -> UUID | None:
    """Hides or restores a model. Its files and history always stay.

    Whether it may be archived now depends on plans and prints, which the caller has to check.
    """
    model = get_model(session, model_id, lock=True)
    before = rows_of(session, [model.id], tables=MODEL_ROWS)

    if not mark_archived(model, archived):
        return None

    item = model_item(model)
    words = history_text.model_archived(item, archived)

    return log(
        session,
        actor,
        "model.archived" if archived else "model.restored",
        item,
        words.sentence,
        words.detail,
        in_model=words.in_model,
        models=[item],
        before=before,
        changes={"archived": change(not archived, archived)},
        changed_values=[model_value(model.id, "archived")],
    )


def mark_archived(model: Model, archived: bool) -> bool:
    """Whether it changed. Without history."""
    if archived == (model.archived_at is not None):
        return False

    model.archived_at = moment_of_change() if archived else None

    return True
