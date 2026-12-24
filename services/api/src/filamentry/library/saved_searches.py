"""Searches that the owner keeps under a name. Each one runs again when it is opened."""

from collections.abc import Collection as SomeOf
from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.core.ids import new_id
from filamentry.library import history_names_text
from filamentry.library.contracts import LostFilter, SavedChange
from filamentry.library.history_text import Words
from filamentry.library.models import Collection, SavedSearch, TagName
from filamentry.library.records import log
from filamentry.library.saved_filters import SavedFilters
from filamentry.library.schemas_names import SavedSearchOut
from filamentry.library.text import clean_label, fold
from filamentry.library.traits import NAME_ORDER
from filamentry.library.undo_rows import Rows, rows_of
from filamentry.library.undo_values import saved_search_value


def list_saved_searches(session: Session) -> list[SavedSearchOut]:
    """A to Z."""
    rows = session.scalars(
        select(SavedSearch).order_by(SavedSearch.name.collate(NAME_ORDER), SavedSearch.id)
    ).all()
    filters = {row.id: SavedFilters.model_validate(row.filters) for row in rows}
    used = {one for saved in filters.values() for one in saved.used_names()}
    existing = _names(session, used)

    return [
        SavedSearchOut(
            id=row.id,
            name=row.name,
            version=row.version,
            filters=filters[row.id],
            lost_filters=[
                LostFilter(field, one, row.names.get(str(one), ""))
                for field in ("tag_ids", "collection_ids")
                for one in getattr(filters[row.id], field)
                if str(one) not in existing
            ],
        )
        for row in rows
    ]


def create_saved_search(
    session: Session, actor: Actor, name: str, filters: SavedFilters
) -> SavedChange:
    name = clean_label(name, "A search name")
    _check_name_is_free(session, name, None)
    search_id = new_id()
    before = rows_of(session, saved_searches=[search_id])
    session.add(
        SavedSearch(
            id=search_id,
            name=name,
            key=fold(name),
            filters=filters.model_dump(mode="json"),
            names=_names(session, filters.used_names()),
        )
    )
    session.flush()
    event_id = _log(
        session,
        actor,
        "saved_search.added",
        search_id,
        history_names_text.search_saved(name),
        before,
    )

    return SavedChange(search_id, event_id)


def update_saved_search(
    session: Session,
    actor: Actor,
    search_id: UUID,
    name: str,
    filters: SavedFilters,
    *,
    version: int,
) -> SavedChange:
    """Renames it, replaces what it searches for, or both. A deleted filter is saved as left out."""
    search = _get(session, search_id, lock=True)
    search.check_version(version)
    name = clean_label(name, "A search name")
    old_name = search.name
    wanted = filters.model_dump(mode="json")
    is_changed = wanted != search.filters

    if name == old_name and not is_changed:
        return SavedChange(search_id)

    _check_name_is_free(session, name, search_id)
    before = rows_of(session, saved_searches=[search_id])
    search.name = name
    search.key = fold(name)
    search.filters = wanted
    # A filter that was deleted meanwhile keeps the name it had.
    search.names = {
        str(one): search.names.get(str(one), "") for one in filters.used_names()
    } | _names(session, filters.used_names())
    is_renamed = name != old_name
    words = (
        history_names_text.search_renamed(old_name, name)
        if is_renamed and not is_changed
        else history_names_text.search_changed(name)
    )
    event_id = _log(
        session,
        actor,
        "saved_search.renamed" if is_renamed and not is_changed else "saved_search.changed",
        search_id,
        words,
        before,
        old_name=old_name,
        name=name,
    )

    return SavedChange(search_id, event_id)


def delete_saved_search(session: Session, actor: Actor, search_id: UUID) -> SavedChange:
    search = _get(session, search_id, lock=True)
    before = rows_of(session, saved_searches=[search_id])
    words = history_names_text.search_deleted(search.name)
    session.delete(search)
    session.flush()
    event_id = _log(session, actor, "saved_search.deleted", search_id, words, before)

    return SavedChange(search_id, event_id)


# --- Tags and collections that a search uses ----------------------------------------------------


def searches_with(session: Session, used_id: UUID) -> list[UUID]:
    """The searches that filter on this tag or collection, locked."""
    session.flush()

    return [
        row.id
        for row in session.scalars(
            select(SavedSearch)
            .order_by(SavedSearch.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if used_id in SavedFilters.model_validate(row.filters).used_names()
    ]


def replace_in_searches(
    session: Session, search_ids: Sequence[UUID], old_id: UUID, by_id: UUID, name: str
) -> None:
    """For a merge: what filtered on the one filters on the other, once."""
    for search_id in search_ids:
        search = session.get_one(SavedSearch, search_id)
        filters = SavedFilters.model_validate(search.filters)
        replaced = {
            field: tuple(
                dict.fromkeys(by_id if one == old_id else one for one in getattr(filters, field))
            )
            for field in ("tag_ids", "collection_ids")
        }
        search.filters = filters.model_copy(update=replaced).model_dump(mode="json")
        others = {key: value for key, value in search.names.items() if key != str(old_id)}
        search.names = {**others, str(by_id): name}

    session.flush()


# --- Helpers ------------------------------------------------------------------------------------


def _get(session: Session, search_id: UUID, *, lock: bool = False) -> SavedSearch:
    search = session.get(SavedSearch, search_id, with_for_update=lock, populate_existing=lock)

    if search is None:
        raise NotFoundError("This saved search doesn't exist any more.")

    return search


def _names(session: Session, used: SomeOf[UUID]) -> dict[str, str]:
    """How the tags and collections with these IDs are called now; the others are left out."""
    tags = session.execute(select(TagName.id, TagName.label).where(TagName.id.in_(used)))
    collections = session.execute(
        select(Collection.id, Collection.name).where(Collection.id.in_(used))
    )

    return {str(row_id): name for row_id, name in (*tags, *collections)}


def _check_name_is_free(session: Session, name: str, own_id: UUID | None) -> None:
    other = session.scalar(
        select(SavedSearch).where(SavedSearch.key == fold(name), SavedSearch.id != own_id)
    )

    if other is not None:
        raise ConflictError(
            f"There is already a saved search “{other.name}”.",
            code="name_taken",
            context={"id": str(other.id), "name": other.name, "version": other.version},
        )


def _log(
    session: Session,
    actor: Actor,
    action: str,
    search_id: UUID,
    words: Words,
    before: Rows,
    *,
    old_name: str | None = None,
    name: str | None = None,
) -> UUID:
    return log(
        session,
        actor,
        action,
        None,
        words.sentence,
        words.detail,
        models=[],
        before=before,
        changes={"name": change(old_name, name)} if old_name != name else {},
        facts={"saved_search_id": str(search_id)},
        changed_values=[saved_search_value(search_id)],
    )
