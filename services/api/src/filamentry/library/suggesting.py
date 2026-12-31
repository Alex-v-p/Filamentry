"""Help while typing, and what to offer when nothing was found (D1, "Search")."""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.library.contracts import (
    ArchivedMatch,
    LibraryQuery,
    ModelSuggestion,
    NameSuggestion,
    NearMisses,
    SuggestedTagMatch,
    SuggestionOrigin,
    Suggestions,
    TagState,
    WithoutFilter,
)
from filamentry.library.files import pictured_files
from filamentry.library.filters import FILTERS
from filamentry.library.indexing import VISIBLE_TAG_STATES
from filamentry.library.matching import FIELDS, match_library, ranges_of, words_found
from filamentry.library.models import (
    Collection,
    CollectionMember,
    Model,
    ModelFile,
    Tag,
    TagName,
)
from filamentry.library.ranking import Library, open_library, ranked_models
from filamentry.library.standings import load_standings
from filamentry.library.text import search_terms, words
from filamentry.library.traits import NAME_ORDER

MAX_MODELS = 4
MAX_NAMES = 3
MAX_ARCHIVED = 3

# Suggestions while typing look only here, in this order.
_SUGGESTED_FROM = FIELDS[: FIELDS.index("tag") + 1]


# --- While typing -------------------------------------------------------------------------------


def suggest(session: Session, text: str) -> Suggestions:
    """Models, tags and collections that have every typed word. Nothing is corrected yet."""
    terms = search_terms(text)

    if not terms:
        return Suggestions((), (), ())

    in_library = Model.archived_at.is_(None)
    tags = (
        select(TagName.id, TagName.label, func.count(Model.id))
        .outerjoin(Tag, (Tag.key == TagName.key) & Tag.state.in_(VISIBLE_TAG_STATES))
        .outerjoin(Model, (Model.id == Tag.model_id) & in_library)
        .group_by(TagName.id)
        .order_by(func.count(Model.id).desc(), TagName.label.collate(NAME_ORDER))
    )
    collections = (
        select(Collection.id, Collection.name, func.count(Model.id))
        .outerjoin(CollectionMember, CollectionMember.collection_id == Collection.id)
        .outerjoin(Model, (Model.id == CollectionMember.model_id) & in_library)
        .group_by(Collection.id)
        .order_by(Collection.name.collate(NAME_ORDER))
    )

    return Suggestions(
        models=_suggested_models(session, text),
        tags=_suggested_names(session, tags, terms),
        collections=_suggested_names(session, collections, terms),
    )


def _suggested_models(session: Session, text: str) -> tuple[ModelSuggestion, ...]:
    matches = match_library(session, text, exact=True, fields=_SUGGESTED_FROM)
    complete = {
        model_id: match
        for model_id, match in matches.by_model.items()
        if match.found == len(matches.terms)
    }
    models = session.scalars(select(Model).where(Model.id.in_(complete))).all()

    def order(model: Model) -> tuple[Any, ...]:
        opened_at = model.last_opened_at

        return (
            complete[model.id].strongest,
            opened_at is None,
            -(opened_at or model.created_at).timestamp(),
            model.id,
        )

    best = sorted(models, key=order)[:MAX_MODELS]
    pictures = _pictures(session, [model.id for model in best])

    return tuple(
        ModelSuggestion(
            model_id=model.id,
            name=model.name,
            is_demo=model.is_demo,
            preview_file_id=pictures.get(model.id),
            reason=complete[model.id].reasons[0],
        )
        for model in best
    )


def _pictures(session: Session, model_ids: Sequence[UUID]) -> dict[UUID, UUID]:
    standings = load_standings(session, model_ids)
    references: dict[UUID, list[ModelFile]] = {model_id: [] for model_id in model_ids}

    for reference in session.scalars(
        select(ModelFile)
        .where(ModelFile.model_id.in_(model_ids))
        .order_by(ModelFile.created_at, ModelFile.id)
    ):
        references[reference.model_id].append(reference)

    pictures = {}

    for model_id, own in references.items():
        in_use = {part.best.revision.id for part in standings.get(model_id, []) if part.best}
        pictured = pictured_files(own, in_use)

        if pictured:
            pictures[model_id] = pictured[0].stored_file_id

    return pictures


def _suggested_names(
    session: Session, names: Any, terms: Sequence[str]
) -> tuple[NameSuggestion, ...]:
    suggested = []

    for row_id, name, count in session.execute(names):
        found = words_found(name, terms)

        if all(found.values()):
            marked = {word for words_of_term in found.values() for word in words_of_term}
            suggested.append(NameSuggestion(row_id, name, ranges_of(name, marked), count))

    # A name that starts with what was typed goes first.
    suggested.sort(key=lambda one: not (one.ranges and one.ranges[0].start == 0))

    return tuple(suggested[:MAX_NAMES])


# --- Nothing found ------------------------------------------------------------------------------


def near_misses(session: Session, query: LibraryQuery) -> NearMisses:
    library = open_library(session, query)
    text = (query.text or "").strip()

    return NearMisses(
        without_filters=tuple(_without_each_filter(library)),
        without_any_filter=len(library.shown(library.passing(_without_filters(library))).models),
        suggested_tags=_matching_suggested_tags(session, text) if text else (),
        archived=_matching_archived(session, text, exact=query.exact) if text else (),
    )


def _without_filters(library: Library) -> LibraryQuery:
    query = library.query

    for one in FILTERS:
        query = one.off(query)

    return query


def _without_each_filter(library: Library) -> list[WithoutFilter]:
    def count(query: LibraryQuery) -> int:
        return len(library.shown(library.passing(query)).models)

    query = library.query
    found = []

    for one in FILTERS:
        if not one.is_on(query):
            continue

        if one.names == ("tag_ids",):
            # Two tags are two filters: each has its own cross.
            found += [
                WithoutFilter(
                    "tag_ids",
                    str(tag_id),
                    count(
                        replace(
                            query,
                            tag_ids=tuple(other for other in query.tag_ids if other != tag_id),
                        )
                    ),
                )
                for tag_id in query.tag_ids
            ]
        else:
            found.append(WithoutFilter(one.names[0], None, count(one.off(query))))

    return found


def _matching_suggested_tags(session: Session, text: str) -> tuple[SuggestedTagMatch, ...]:
    """Suggested tags that say all the words, or that the words say completely."""
    terms = search_terms(text)
    rows = session.execute(
        select(Tag, Model)
        .join(Model, Model.id == Tag.model_id)
        .where(
            Tag.state == TagState.SUGGESTED,
            Tag.proposal_id.is_not(None),
            Model.archived_at.is_(None),
        )
        .order_by(Tag.key, Model.name.collate(NAME_ORDER), Model.id)
    )
    found = []

    for tag, model in rows:
        in_tag = words_found(tag.label, terms)
        said = set().union(*in_tag.values())
        says_every_word = bool(terms) and all(in_tag.values())

        matches = says_every_word or said == set(words(tag.label))

        # A suggested tag always has both; the check is for the types.
        if tag.proposal_id is not None and tag.origin is not None and matches:
            found.append(
                SuggestedTagMatch(
                    proposal_id=tag.proposal_id,
                    model_id=model.id,
                    model_name=model.name,
                    is_demo=model.is_demo,
                    tag=tag.label,
                    origin=SuggestionOrigin(tag.origin),
                    is_sample=tag.origin == SuggestionOrigin.SAMPLE_AI,
                )
            )

    return tuple(found)


def _matching_archived(session: Session, text: str, *, exact: bool) -> tuple[ArchivedMatch, ...]:
    ranking = ranked_models(session, LibraryQuery(text=text, exact=exact, archived_only=True))
    best = ranking.model_ids[:MAX_ARCHIVED]
    models = {model.id: model for model in session.scalars(select(Model).where(Model.id.in_(best)))}

    return tuple(
        ArchivedMatch(model_id, models[model_id].name, models[model_id].is_demo)
        for model_id in best
    )
