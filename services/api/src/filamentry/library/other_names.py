"""The other names of models, one by one, for the page about tags and names."""

from collections.abc import Callable
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.library import history_text
from filamentry.library.catalogue import MAX_NAMES, alias_labels, too_many_names
from filamentry.library.contracts import OtherName, SavedChange
from filamentry.library.indexing import reindex
from filamentry.library.models import Alias, Model
from filamentry.library.records import get_model, log, model_item
from filamentry.library.text import clean_label, fold
from filamentry.library.traits import NAME_ORDER
from filamentry.library.undo_rows import rows_of
from filamentry.library.undo_values import model_value


def list_other_names(session: Session, *, limit: int, offset: int) -> tuple[list[OtherName], int]:
    """By model, then A to Z. Those of archived models are left out."""
    named = (
        select(Alias, Model.name)
        .join(Model, Model.id == Alias.model_id)
        .where(Model.archived_at.is_(None))
    )
    total = session.scalar(select(func.count()).select_from(named.subquery())) or 0
    rows = session.execute(
        named.order_by(
            Model.name.collate(NAME_ORDER), Model.id, Alias.label.collate(NAME_ORDER), Alias.id
        )
        .limit(limit)
        .offset(offset)
    )

    return [
        OtherName(alias.id, alias.model_id, model_name, alias.label, alias.version)
        for alias, model_name in rows
    ], total


def add_other_name(session: Session, actor: Actor, model_id: UUID, name: str) -> SavedChange:
    """A name that the model has already changes nothing."""
    name = clean_label(name, "A name")
    model = get_model(session, model_id, lock=True)
    existing = session.scalar(
        select(Alias).where(Alias.model_id == model.id, Alias.key == fold(name))
    )

    if existing is not None:
        return SavedChange(existing.id)

    if len(alias_labels(session, model.id)) >= MAX_NAMES:
        raise too_many_names()

    alias = Alias(model_id=model.id, key=fold(name), label=name)
    event_id = _change(session, actor, model, lambda: session.add(alias))

    return SavedChange(alias.id, event_id, 1)


def rename_other_name(
    session: Session, actor: Actor, name_id: UUID, name: str, *, version: int
) -> SavedChange:
    name = clean_label(name, "A name")
    model, alias = _lock(session, name_id)
    alias.check_version(version)

    if alias.label == name:
        return SavedChange(name_id)

    other = session.scalar(
        select(Alias).where(
            Alias.model_id == model.id, Alias.key == fold(name), Alias.id != name_id
        )
    )

    if other is not None:
        raise ConflictError(
            f"This model already has the name “{other.label}”.",
            code="name_taken",
            context={"id": str(other.id), "name": other.label, "version": other.version},
        )

    def rename() -> None:
        alias.label = name
        alias.key = fold(name)

    return SavedChange(name_id, _change(session, actor, model, rename), 1)


def merge_other_names(session: Session, actor: Actor, name_id: UUID, into_id: UUID) -> SavedChange:
    """The first name goes, because the model has the other one."""
    model, alias = _lock(session, name_id)
    into = session.get(Alias, into_id)

    if into is None or into.model_id != model.id or into is alias:
        raise ConflictError("Pick another name of the same model.", code="same_name")

    return SavedChange(into_id, _change(session, actor, model, lambda: session.delete(alias)), 1)


def delete_other_name(session: Session, actor: Actor, name_id: UUID) -> SavedChange:
    model, alias = _lock(session, name_id)

    return SavedChange(name_id, _change(session, actor, model, lambda: session.delete(alias)), 1)


def _lock(session: Session, name_id: UUID) -> tuple[Model, Alias]:
    """Locks the model and reads the name again, as the lock holder before us left it."""
    alias = session.get(Alias, name_id)

    if alias is not None:
        model = get_model(session, alias.model_id, lock=True)
        alias = session.get(Alias, name_id, populate_existing=True)

        if alias is not None:
            return model, alias

    raise NotFoundError("This name doesn't exist any more.")


def _change(session: Session, actor: Actor, model: Model, make: Callable[[], object]) -> UUID:
    """One entry, as when the names are changed with the rest of the model."""
    before = rows_of(session, [model.id], tables=("alias",))
    old_names = alias_labels(session, model.id)
    make()
    session.flush()
    # An edit form that was open before this would otherwise undo it.
    model.updated_at = utc_now()
    changes = {"aliases": change(old_names, alias_labels(session, model.id))}
    item = model_item(model)
    words = history_text.model_field_changed(
        item, history_text.field_change("aliases", changes["aliases"])
    )
    event_id = log(
        session,
        actor,
        "model.updated",
        item,
        words.sentence,
        words.detail,
        models=[item],
        before=before,
        changes=changes,
        changed_values=[model_value(model.id, "aliases")],
    )
    reindex(session, model.id)

    return event_id
