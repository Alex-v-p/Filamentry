"""Models themselves: creating, editing, collections, favourites and archiving."""

from collections.abc import Sequence
from dataclasses import asdict, dataclass
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, InvalidInputError
from filamentry.core.ids import new_id
from filamentry.library.contracts import CreatedModel, NewModel, PartKind
from filamentry.library.indexing import reindex
from filamentry.library.models import Alias, Collection, CollectionMember, Model, Part
from filamentry.library.records import get_model, log
from filamentry.library.sources import add_source
from filamentry.library.tags import add_tag, change_tags
from filamentry.library.text import clean_label, fold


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


def _collection_id(session: Session, name: str) -> UUID:
    name = clean_label(name, "A collection name")
    session.execute(
        insert(Collection)
        .values(id=new_id(), name=name, key=fold(name), created_at=utc_now())
        .on_conflict_do_nothing(index_elements=[Collection.key])
    )

    return session.scalars(select(Collection.id).where(Collection.key == fold(name))).one()


def _join_collection(session: Session, model_id: UUID, name: str) -> bool:
    joined = session.execute(
        insert(CollectionMember)
        .values(collection_id=_collection_id(session, name), model_id=model_id)
        .on_conflict_do_nothing()
        .returning(CollectionMember.model_id)
    ).scalar_one_or_none()

    return joined is not None


def _leave_collection(session: Session, model_id: UUID, name: str) -> bool:
    collection = select(Collection.id).where(Collection.key == fold(name)).scalar_subquery()
    left = session.execute(
        delete(CollectionMember)
        .where(CollectionMember.model_id == model_id, CollectionMember.collection_id == collection)
        .returning(CollectionMember.model_id)
    ).scalar_one_or_none()

    return left is not None


def collection_names(session: Session, model_id: UUID) -> list[str]:
    return list(
        session.scalars(
            select(Collection.name)
            .join(CollectionMember, CollectionMember.collection_id == Collection.id)
            .where(CollectionMember.model_id == model_id)
            .order_by(Collection.key)
        )
    )


def list_collection_names(session: Session) -> list[str]:
    return list(session.scalars(select(Collection.name).order_by(Collection.key)))


def alias_labels(session: Session, model_id: UUID) -> list[str]:
    return list(
        session.scalars(select(Alias.label).where(Alias.model_id == model_id).order_by(Alias.key))
    )


def _replace_aliases(session: Session, model_id: UUID, labels: Sequence[str]) -> None:
    wanted = {fold(label): clean_label(label, "An alias") for label in labels}
    session.execute(delete(Alias).where(Alias.model_id == model_id))
    session.add_all(Alias(model_id=model_id, key=key, label=label) for key, label in wanted.items())


def create_model(session: Session, actor: Actor, new: NewModel) -> CreatedModel:
    """Adds a model with its first part, so a simple model needs no further step."""
    model = Model(
        name=clean_label(new.name, "A model name"),
        description=new.description,
        creator=new.creator,
        origin=new.origin,
        licence=new.licence,
        attribution=new.attribution,
        notes=new.notes,
    )
    session.add(model)
    session.flush()
    part = Part(model_id=model.id, name=None, quantity=1, kind=PartKind.NEEDED, position=0)
    session.add(part)
    session.flush()
    _replace_aliases(session, model.id, new.aliases)

    for name in new.collections:
        _join_collection(session, model.id, name)

    log(
        session,
        actor,
        "model.added",
        "model",
        model.id,
        f"Added model “{model.name}”",
        label=model.name,
    )

    if new.source_url:
        add_source(session, actor, model.id, new.source_url)

    for label in new.tags:
        add_tag(session, actor, model.id, label)

    reindex(session, model.id)

    return CreatedModel(model_id=model.id, part_id=part.id)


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
    changes: dict[str, dict[str, object]] = {}
    values = asdict(details)
    values["name"] = clean_label(details.name, "A model name")

    for field, value in values.items():
        before = getattr(model, field)

        if value != before:
            changes[field] = {"from": before, "to": value}
            setattr(model, field, value)

    before_aliases = alias_labels(session, model.id)
    before_collections = collection_names(session, model.id)

    if {fold(label) for label in aliases} != {fold(label) for label in before_aliases}:
        changes["aliases"] = {"from": before_aliases, "to": list(aliases)}
        _replace_aliases(session, model.id, aliases)

    wanted = {fold(name) for name in collections}

    if wanted != {fold(name) for name in before_collections}:
        changes["collections"] = {"from": before_collections, "to": list(collections)}

        for name in before_collections:
            if fold(name) not in wanted:
                _leave_collection(session, model.id, name)

        for name in collections:
            _join_collection(session, model.id, name)

    if not changes:
        return

    # Aliases and collections live in other tables; the model's version still has to move.
    model.updated_at = utc_now()
    log(
        session,
        actor,
        "model.updated",
        "model",
        model.id,
        f"Changed “{model.name}”",
        label=model.name,
        changes=changes,
    )
    reindex(session, model.id)


def set_description(
    session: Session, actor: Actor, model_id: UUID, description: str, *, based_on: str | None
) -> None:
    """Writes an accepted suggestion, unless the description it was based on has changed."""
    model = get_model(session, model_id, lock=True)
    before = model.description

    if before == description:
        return

    if before != based_on:
        raise ConflictError(
            "This changed after the suggestion was made. Look at the current value and ask again.",
            code="changed_since_suggested",
        )

    model.description = description
    log(
        session,
        actor,
        "model.updated",
        "model",
        model.id,
        f"Changed “{model.name}”",
        label=model.name,
        changes={"description": {"from": before, "to": description}},
    )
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

    name = model.name
    _set_quietly(session, model, favourited_at=utc_now() if favourite else None)
    log(
        session,
        actor,
        "model.favourited" if favourite else "model.unfavourited",
        "model",
        model_id,
        f"Added “{name}” to favourites" if favourite else f"Removed “{name}” from favourites",
        label=name,
    )


def mark_opened(session: Session, model_id: UUID) -> None:
    """For the recently opened list. Looking is not history."""
    _set_quietly(session, get_model(session, model_id), last_opened_at=utc_now())


def set_archived(session: Session, actor: Actor, model_id: UUID, archived: bool) -> None:
    """Hides or restores a model. Its files and history always stay."""
    model = get_model(session, model_id, lock=True)

    if archived == (model.archived_at is not None):
        return

    model.archived_at = utc_now() if archived else None
    log(
        session,
        actor,
        "model.archived" if archived else "model.restored",
        "model",
        model.id,
        f"{'Archived' if archived else 'Restored'} “{model.name}”",
        label=model.name,
    )


def _bulk_models(session: Session, model_ids: Sequence[UUID]) -> list[Model]:
    if not model_ids:
        raise InvalidInputError("Pick at least one model.")

    # A fixed order, so two bulk changes cannot wait for each other.
    return [get_model(session, model_id, lock=True) for model_id in sorted(set(model_ids))]


def bulk_tags(
    session: Session,
    actor: Actor,
    model_ids: Sequence[UUID],
    add: Sequence[str],
    remove: Sequence[str],
) -> int:
    """Adds and removes tags on several models. Returns how many models were addressed."""
    models = _bulk_models(session, model_ids)

    for model in models:
        change_tags(session, actor, model.id, add, remove)

    log(
        session,
        actor,
        "models.tagged",
        "library",
        None,
        f"Changed the tags of {len(models)} models",
        changes={
            "tags": {"added": list(add), "removed": list(remove)},
            "models": {"ids": [str(model.id) for model in models]},
        },
    )

    return len(models)


def bulk_collections(
    session: Session,
    actor: Actor,
    model_ids: Sequence[UUID],
    add: Sequence[str],
    remove: Sequence[str],
) -> int:
    models = _bulk_models(session, model_ids)
    changed = []

    for model in models:
        joined = [_join_collection(session, model.id, name) for name in add]
        left = [_leave_collection(session, model.id, name) for name in remove]

        if any(joined) or any(left):
            # An edit form that was open before this would otherwise undo it.
            model.updated_at = utc_now()
            changed.append(str(model.id))

    log(
        session,
        actor,
        "models.collected",
        "library",
        None,
        f"Changed the collections of {len(changed)} models",
        changes={
            "collections": {"added": list(add), "removed": list(remove)},
            "models": {"ids": changed},
        },
    )

    return len(models)
