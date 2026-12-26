"""Editing a model: everything of the form "Edit" in one save, with one entry and one Undo."""

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import CHANGED_SINCE, Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import (
    ChangedElsewhereError,
    ConflictError,
    FieldProblem,
    InvalidInputError,
)
from filamentry.library import history_text
from filamentry.library.catalogue import (
    MAX_NAMES,
    alias_labels,
    clean_aliases,
    replace_aliases,
    too_many_names,
)
from filamentry.library.contracts import ModelEdit
from filamentry.library.history_text import Words
from filamentry.library.indexing import reindex
from filamentry.library.memberships import (
    collections_of,
    join_collection,
    leave_collection,
    not_in,
)
from filamentry.library.models import Collection, Model, SourceLink
from filamentry.library.records import collection_item, get_model, log, model_item
from filamentry.library.sources import save_link
from filamentry.library.tag_history import TagsChange, log_turned_down, visible_labels
from filamentry.library.tags import apply_tags
from filamentry.library.text import check_url, clean_label, fold, text_or_none, url_key
from filamentry.library.undo_rows import Rows, rows_of
from filamentry.library.undo_values import (
    collection_unused,
    collection_value,
    link_value,
    model_value,
    tag_unused,
    tag_value,
)

type Changes = dict[str, dict[str, Any]]

# What can be typed now (D2, "Limits and validation"). A longer text from before, such as one from
# a file, stays as it is until it is changed.
_LONGEST = {"name": 120, "description": 500, "creator": 120, "licence": 120, "notes": 4000}
_LONGEST_OTHER_NAME = 120
_LONGEST_TAG = 40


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


# --- What the form shows ------------------------------------------------------------------------


@dataclass(frozen=True)
class EditableValues:
    """The present values of the form "Edit", and ``basis``: a fingerprint of them.

    The version of a model says nothing here. Tags and links are saved apart and leave it alone,
    while a star moves nothing that the form shows.
    """

    name: str
    description: str | None
    creator: str | None
    licence: str | None
    notes: str | None
    other_names: tuple[str, ...]
    collections: tuple[str, ...]
    tags: tuple[str, ...]
    links: tuple[str, ...]

    @property
    def basis(self) -> str:
        text = json.dumps(asdict(self), sort_keys=True, ensure_ascii=False)

        return hashlib.sha256(text.encode()).hexdigest()[:32]


def editable_values(
    model: Model,
    *,
    other_names: Sequence[str],
    collections: Sequence[str],
    tags: Sequence[str],
    links: Sequence[str],
) -> EditableValues:
    """The lists in any order: the order doesn't count as a change."""
    return EditableValues(
        name=model.name,
        description=text_or_none(model.description),
        creator=text_or_none(model.creator),
        licence=text_or_none(model.licence),
        notes=text_or_none(model.notes),
        other_names=tuple(sorted(other_names)),
        collections=tuple(sorted(collections)),
        tags=tuple(sorted(tags)),
        links=tuple(sorted(links)),
    )


def _links_of(session: Session, model_id: UUID) -> list[SourceLink]:
    return list(
        session.scalars(
            select(SourceLink)
            .where(SourceLink.model_id == model_id)
            .order_by(SourceLink.created_at, SourceLink.id)
        )
    )


# --- Saving -------------------------------------------------------------------------------------


def save_details(session: Session, actor: Actor, model_id: UUID, edit: ModelEdit) -> UUID | None:
    """Saves every field or none. None: nothing was different.

    Changed on another device since the form was filled: refused with the present values, so that
    the page can ask about the fields that differ. Nothing is overwritten by itself.
    """
    model = get_model(session, model_id, lock=True)
    links = _links_of(session, model.id)
    present = editable_values(
        model,
        other_names=alias_labels(session, model.id),
        collections=[one.name for one in collections_of(session, model.id)],
        tags=visible_labels(session, model.id),
        links=[link.url for link in links],
    )

    if edit.basis != present.basis:
        error = ChangedElsewhereError(model.version)
        error.context |= {"basis": present.basis, "current": asdict(present)}

        raise error

    _check_lengths(present, edit)
    before = rows_of(session, [model.id], tables=_EDITED_ROWS)
    changes: Changes = {}
    values = {
        "name": edit.name,
        "description": edit.description,
        "creator": edit.creator,
        "licence": edit.licence,
        "notes": edit.notes,
    }
    saved = _Saved(
        *_change_values(session, model, values, edit.other_names, edit.collections, changes),
        tags=_change_tags(session, model, edit.tags, changes),
        link_ids=_change_link(session, model, links, edit, changes),
    )

    return _finish(session, actor, model, before, changes, saved)


def _check_lengths(present: EditableValues, edit: ModelEdit) -> None:
    problems = [
        FieldProblem(field=field, message=f"At most {longest:,} characters.")
        for field, longest in _LONGEST.items()
        if (new := text_or_none(getattr(edit, field))) is not None
        and len(new) > longest
        and new != getattr(present, field)
    ]

    for field, longest in (("other_names", _LONGEST_OTHER_NAME), ("tags", _LONGEST_TAG)):
        added = set(getattr(edit, field)) - set(getattr(present, field))

        if any(len(label.strip()) > longest for label in added):
            problems.append(FieldProblem(field=field, message=f"At most {longest} characters."))

    if problems:
        raise InvalidInputError("Some texts are too long.", errors=problems)


_EDITED_ROWS = ("model", "alias", "member", "tag", "tag_proposal", "link")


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
    """The details without tags and link, for a caller that read the version of the model."""
    model = get_model(session, model_id, lock=True)
    model.check_version(version)
    before = rows_of(session, [model.id], tables=("model", "alias", "member"))
    changes: Changes = {}
    joined, left = _change_values(session, model, asdict(details), aliases, collections, changes)

    return _finish(session, actor, model, before, changes, _Saved(joined, left))


@dataclass(frozen=True)
class _Saved:
    joined: Sequence[Collection]
    left: Sequence[Collection]
    tags: TagsChange | None = None
    link_ids: Sequence[UUID] = ()


def _change_values(
    session: Session,
    model: Model,
    values: Mapping[str, str | None],
    aliases: Sequence[str],
    collections: Sequence[str],
    changes: Changes,
) -> tuple[list[Collection], list[Collection]]:
    """Returns the collections that the model joined, and those that it left."""
    cleaned = {field: text_or_none(value) for field, value in values.items()}
    cleaned["name"] = clean_label(values["name"] or "", "A model name")

    for field, value in cleaned.items():
        old_value = text_or_none(getattr(model, field))

        if value != old_value:
            changes[field] = change(old_value, value)
            setattr(model, field, value)

    if "description" in changes:
        # It is the owner's own text from now on.
        model.description_proposal_id = None
        model.description_accepted_at = None

    old_aliases = alias_labels(session, model.id)
    wanted_aliases = clean_aliases(aliases)

    if len(wanted_aliases) > max(MAX_NAMES, len(old_aliases)):
        raise too_many_names()

    if sorted(wanted_aliases.values()) != sorted(old_aliases):
        replace_aliases(session, model.id, wanted_aliases)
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

    return joined, left


def _change_collections(session: Session, model_id: UUID, names: Sequence[str]) -> None:
    wanted = {fold(name) for name in names}

    for collection in collections_of(session, model_id):
        if collection.key not in wanted:
            leave_collection(session, model_id, collection.name)

    for name in names:
        join_collection(session, model_id, name)


def _change_tags(
    session: Session, model: Model, wanted: Sequence[str], changes: Changes
) -> TagsChange | None:
    """A tag that stays keeps where it came from; one that goes isn't suggested again."""
    keys = {fold(label) for label in wanted}
    removed = [label for label in visible_labels(session, model.id) if fold(label) not in keys]
    changed = apply_tags(session, model, add=wanted, remove=removed)

    if changed is not None:
        changes |= changed.changes()

    return changed


def _change_link(
    session: Session,
    model: Model,
    links: Sequence[SourceLink],
    edit: ModelEdit,
    changes: Changes,
) -> list[UUID]:
    """The one link of the form. Emptying the field removes it."""
    if not edit.has_link_field:
        return []

    if len(links) > 1:
        raise ConflictError(
            "This model has several links. Change them on its page.", code="several_links"
        )

    old = links[0] if links else None
    typed = text_or_none(edit.link)
    url = check_url(typed) if typed else None
    old_url = old.url if old else None

    if url == old_url:
        return []

    changes["link"] = change(old_url, url)

    if url is None:
        assert old is not None  # noqa: S101 - otherwise both are None
        session.delete(old)
        session.flush()

        return [old.id]

    if old is None:
        return [save_link(session, model.id, url, None).id]

    old.url = url
    old.url_key = url_key(url)
    old.not_working_since = None

    return [old.id]


def _finish(
    session: Session,
    actor: Actor,
    model: Model,
    before: Rows,
    changes: Changes,
    saved: _Saved,
) -> UUID | None:
    """Writes the one entry about everything that changed."""
    if saved.tags is not None:
        log_turned_down(session, actor, model, saved.tags)

    if not changes:
        return None

    # Aliases, collections, tags and links live in other tables; the version still has to move.
    model.updated_at = utc_now()
    item = model_item(model)
    joined_items = [collection_item(collection) for collection in saved.joined]
    left_items = [collection_item(collection) for collection in saved.left]
    words = _words(model, changes, saved)
    tags = [*saved.tags.added, *saved.tags.removed] if saved.tags else []
    in_other_tables = ("collections", "tags", "link")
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
            *[model_value(model.id, field) for field in changes if field not in in_other_tables],
            *[collection_value(model.id, one.id) for one in (*saved.joined, *saved.left)],
            *[tag_value(model.id, one.label) for one in tags],
            *[link_value(link_id) for link_id in saved.link_ids],
        ],
        ends_undo={
            **{collection_unused(one.id): CHANGED_SINCE for one in saved.joined},
            **{
                tag_unused(one.label): CHANGED_SINCE
                for one in (saved.tags.added if saved.tags else ())
            },
        },
    )
    reindex(session, model.id)

    return event_id


def _words(model: Model, changes: Changes, saved: _Saved) -> Words:
    item = model_item(model)
    in_words = [history_text.field_change(field, values) for field, values in changes.items()]

    if len(changes) > 1:
        return history_text.model_details_changed(item, in_words)

    ((field, values),) = changes.items()

    if field == "name":
        return history_text.model_renamed(item, values["from"])

    if field == "collections":
        joined = [collection_item(collection) for collection in saved.joined]
        left = [collection_item(collection) for collection in saved.left]

        return history_text.collections_changed(item, joined, left, in_words[0])

    if field == "tags" and saved.tags is not None:
        return saved.tags.words(item)

    return history_text.model_field_changed(item, in_words[0])
