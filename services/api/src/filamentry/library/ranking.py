"""Which models a query shows, and in which order."""

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from filamentry.library.contracts import (
    FitState,
    LibraryCounts,
    LibraryQuery,
    LibrarySort,
    Ranking,
    ResultLayout,
    SearchOutcome,
)
from filamentry.library.filters import FILTERS, passing, resolve_names
from filamentry.library.matching import FIELDS, Matches, match_library
from filamentry.library.models import Model, TagName
from filamentry.library.traits import NAME_ORDER, ModelTraits, load_traits, with_unconfirmed

# "Related" beside one clear match.
MAX_RELATED = 6

# One model is clear when it has this share of the words, and this many times those of the next.
_CLEAR_SHARE = 0.6
_CLEAR_LEAD = 2


@dataclass(frozen=True)
class Shown:
    models: list[ModelTraits]
    layout: ResultLayout | None = None  # None without search words


@dataclass(frozen=True)
class Library:
    """The models a query is about, with the words of the query already looked up.

    The words, "the other filters" and one more filter are asked of the same models many times:
    for the counts behind every choice.
    """

    models: Sequence[ModelTraits]
    query: LibraryQuery
    matches: Matches | None

    def passing(self, query: LibraryQuery | None = None) -> list[ModelTraits]:
        """Those that pass the filters of this query, whatever words they have."""
        return passing(self.models, query or self.query)

    def shown(self, passed: Sequence[ModelTraits]) -> Shown:
        """What the page shows of these: with search words only the models that match."""
        if self.matches is None:
            return Shown(_in_order(passed, self.query))

        return self._arranged(passed, self.matches)

    def _arranged(self, passed: Sequence[ModelTraits], matches: Matches) -> Shown:
        """The layout of the results, by the fixed rule of D1, "Which layout"."""
        found = [
            model for model in _in_order(passed, LibraryQuery()) if model.id in matches.by_model
        ]
        by_model = matches.by_model
        # Stable, so models that match equally well stay in the order of last opened.
        best_first = sorted(
            found,
            key=lambda model: (
                -by_model[model.id].found,
                by_model[model.id].strongest,
                model.fit is not FitState.FITS,
            ),
        )

        if not best_first:
            return Shown([], ResultLayout.NONE)

        counts = [by_model[model.id].found for model in best_first]
        with_all = counts.count(len(matches.terms))

        if with_all > 1:
            return Shown(self._sorted(best_first[:with_all]), ResultLayout.SEVERAL)

        next_best = counts[1] if len(counts) > 1 else 0
        is_far_ahead = (
            counts[0] >= _CLEAR_SHARE * len(matches.terms) and counts[0] >= _CLEAR_LEAD * next_best
        )

        if with_all == 1 or is_far_ahead:
            return Shown(best_first[: 1 + MAX_RELATED], ResultLayout.ONE)

        return Shown(self._sorted(best_first), ResultLayout.SOME_WORDS)

    def _sorted(self, best_first: list[ModelTraits]) -> list[ModelTraits]:
        if self.query.sort in (None, LibrarySort.RELEVANCE):
            return best_first[::-1] if self.query.reverse else best_first

        chosen = {model.id for model in best_first}

        # From the order of the library, so that equal models stand by name.
        return _in_order([model for model in self.models if model.id in chosen], self.query)


class ModelCache:
    """What the filters know about every model, read once: for a caller that asks many times,
    such as the contents list with its saved searches. It lasts as long as one request."""

    def __init__(self) -> None:
        self._traits: list[ModelTraits] | None = None

    def traits(self, session: Session) -> list[ModelTraits]:
        if self._traits is None:
            self._traits = load_traits(session)

        return self._traits


def open_library(
    session: Session,
    query: LibraryQuery,
    *,
    among: Collection[UUID] | None = None,
    cache: ModelCache | None = None,
) -> Library:
    query = resolve_names(session, query)
    models = (cache or ModelCache()).traits(session)
    models = with_unconfirmed(session, models, query.unconfirmed)

    if among is not None:
        allowed = set(among)
        models = [model for model in models if model.id in allowed]

    matches = None

    if query.text and query.text.strip():
        archived = True if query.archived_only else None if query.include_archived else False
        matches = match_library(session, query.text, exact=query.exact, archived=archived)

    return Library(models, query, matches)


# --- Order --------------------------------------------------------------------------------------


type _Value = Callable[[ModelTraits], Any]


def _last_opened(model: ModelTraits) -> datetime | None:
    return model.opened_at


_BY_VALUE: dict[LibrarySort, _Value] = {
    LibrarySort.RECENT: _last_opened,
    LibrarySort.RELEVANCE: _last_opened,
    LibrarySort.LAST_PRINTED: lambda model: model.last_printed_at,
    LibrarySort.ADDED: lambda model: model.added_at,
    LibrarySort.UPDATED: lambda model: model.updated_at,
}


def _in_order(by_name: Sequence[ModelTraits], query: LibraryQuery) -> list[ModelTraits]:
    """``by_name`` is in the order of ``load_traits``. Unknown stays last, also turned round."""
    sort = query.sort or LibrarySort.RECENT

    if sort is LibrarySort.NAME:
        return list(reversed(by_name)) if query.reverse else list(by_name)

    value = _BY_VALUE[sort]
    known = [model for model in by_name if value(model) is not None]
    unknown = [model for model in by_name if value(model) is None]
    # ``sorted`` keeps equal models in their order, in both directions.
    known = sorted(known, key=value, reverse=not query.reverse)

    if sort in (LibrarySort.RECENT, LibrarySort.RELEVANCE):
        # Never opened: the newest first.
        unknown = sorted(unknown, key=lambda model: model.added_at, reverse=True)

    return known + unknown


# --- Public functions ---------------------------------------------------------------------------


def ranked_models(
    session: Session,
    query: LibraryQuery,
    *,
    among: Collection[UUID] | None = None,
    cache: ModelCache | None = None,
) -> Ranking:
    """The models that pass every filter, in the asked order.

    ``among`` leaves out others before the layout of search results is chosen: for a caller with
    filters that the library doesn't know.
    """
    sort = query.sort or LibrarySort.RECENT
    names_only = replace(query, favourites_only=False)

    if (
        not (query.text and query.text.strip())
        and not query.recent_only
        and not query.tags
        and not query.collections
        and sort is not LibrarySort.LAST_PRINTED
        and not any(one.is_on(names_only) for one in FILTERS)
    ):
        return _rank_by_model(session, query, sort, among)

    library = open_library(session, query, among=among, cache=cache)
    shown = library.shown(library.passing())
    model_ids = tuple(model.id for model in shown.models)

    if library.matches is None or shown.layout is None:
        return Ranking(model_ids)

    matches = library.matches
    # Beside one clear match the others are only related.
    told = model_ids[:1] if shown.layout is ResultLayout.ONE else model_ids
    matched_fields = {field for model_id in told for field in matches.by_model[model_id].fields}

    return Ranking(
        model_ids=model_ids,
        reasons={model_id: matches.by_model[model_id].reasons for model_id in model_ids},
        search=SearchOutcome(
            layout=shown.layout,
            corrections=matches.corrections,
            matched_fields=tuple(field for field in FIELDS if field in matched_fields),
        ),
    )


def _rank_by_model(
    session: Session, query: LibraryQuery, sort: LibrarySort, among: Collection[UUID] | None
) -> Ranking:
    """Use only the model row when related rows can't affect the result."""
    statement = select(Model.id)

    if query.archived_only:
        statement = statement.where(Model.archived_at.is_not(None))
    elif not query.include_archived:
        statement = statement.where(Model.archived_at.is_(None))

    if query.favourites_only:
        statement = statement.where(Model.favourited_at.is_not(None))

    if among is not None:
        statement = statement.where(Model.id.in_(among))

    by_name = (func.lower(Model.name).collate(NAME_ORDER), Model.created_at, Model.id)
    order: tuple[Any, ...]

    if sort is LibrarySort.NAME:
        order = tuple(one.desc() for one in by_name) if query.reverse else by_name
    elif sort in (LibrarySort.RECENT, LibrarySort.RELEVANCE):
        opened = Model.last_opened_at.asc() if query.reverse else Model.last_opened_at.desc()
        unopened = case((Model.last_opened_at.is_(None), Model.created_at)).desc()
        order = (opened.nulls_last(), unopened, *by_name)
    else:
        moment = Model.created_at if sort is LibrarySort.ADDED else Model.updated_at
        order = (moment.asc() if query.reverse else moment.desc(), *by_name)

    return Ranking(tuple(session.scalars(statement.order_by(*order))))


def library_counts(session: Session) -> LibraryCounts:
    models = load_traits(session)
    in_library = [model for model in models if not model.is_archived]

    return LibraryCounts(
        all_models=len(in_library),
        favourites=sum(model.is_favourite for model in in_library),
        recently_opened=sum(model.is_recent for model in in_library),
        archived=len(models) - len(in_library),
        tags=session.scalar(select(func.count()).select_from(TagName)) or 0,
    )
