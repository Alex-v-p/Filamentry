"""The library's filters. Each rule stands here once; see docs/design/D1.md, "Filters"."""

from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, fields, replace
from datetime import date, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.core.settings import get_settings
from filamentry.library.contracts import (
    NOT_PRINTED,
    UNKNOWN,
    Filament,
    LibraryQuery,
    PartCount,
    PrintedWithin,
)
from filamentry.library.models import Collection as CollectionRow
from filamentry.library.models import TagName
from filamentry.library.revisions import local_today
from filamentry.library.sizes import size_class
from filamentry.library.text import fold
from filamentry.library.traits import ModelTraits

type Rule = Callable[[ModelTraits, LibraryQuery], bool]


def resolve_names(session: Session, query: LibraryQuery) -> LibraryQuery:
    """The same query with tags and collections by ID.

    A name that doesn't exist gets an ID that no model has, so it finds nothing instead of
    everything.
    """
    nobody = UUID(int=0)

    def ids(names: Sequence[str], table: Any) -> tuple[UUID, ...]:
        keys = [fold(name) for name in names]
        rows = session.execute(select(table.key, table.id).where(table.key.in_(keys)))
        found = {row.key: row.id for row in rows}

        return tuple(found.get(key, nobody) for key in keys)

    return replace(
        query,
        tags=(),
        tag_ids=tuple(dict.fromkeys((*query.tag_ids, *ids(query.tags, TagName)))),
        collections=(),
        collection_ids=(*query.collection_ids, *ids(query.collections, CollectionRow)),
    )


# --- The rules ----------------------------------------------------------------------------------


def is_chosen(value: str | None, chosen: Collection[str]) -> bool:
    """Whether the filter's choices have this name; without a choice every name passes.

    "Unknown" is a choice of its own. Capitals, accents and extra spaces don't count.
    """
    return not chosen or fold(value or UNKNOWN) in {fold(one) for one in chosen}


def _has_filament(model: ModelTraits, query: LibraryQuery) -> bool:
    """Material and colour are about the same filament."""
    return any(
        is_chosen(one.material, query.materials) and is_chosen(one.colour_name, query.colours)
        for one in model.filaments or (Filament(None, None),)
    )


def _is_collected(model: ModelTraits, query: LibraryQuery) -> bool:
    if not query.collection_ids and not query.without_collection:
        return True

    is_loose = query.without_collection and not model.collection_ids

    return is_loose or not model.collection_ids.isdisjoint(query.collection_ids)


def _was_printed_on(model: ModelTraits, query: LibraryQuery) -> bool:
    if not query.printers:
        return True

    if not model.printers:
        return NOT_PRINTED in query.printers

    return any(is_chosen(printer, query.printers) for printer in model.printers)


def _was_printed_within(model: ModelTraits, query: LibraryQuery) -> bool:
    return (
        query.printed_within is None or printed_within(model, query) in _MEANS[query.printed_within]
    )


# "In the last 30 days" has the last 7 days in it.
_MEANS = {
    PrintedWithin.DAYS_7: {PrintedWithin.DAYS_7},
    PrintedWithin.DAYS_30: {PrintedWithin.DAYS_7, PrintedWithin.DAYS_30},
    PrintedWithin.OLDER: {PrintedWithin.OLDER},
    PrintedWithin.NEVER: {PrintedWithin.NEVER},
}


def printed_within(model: ModelTraits, query: LibraryQuery) -> PrintedWithin | None:
    """None: it was printed, but nobody knows when."""
    if not model.printers:
        return PrintedWithin.NEVER

    if model.last_printed_at is None:
        return None

    today = _today(model, query)
    day = model.last_printed_at.astimezone(ZoneInfo(get_settings().timezone)).date()

    # Today counts, so 7 days are today and the 6 before.
    if day > today - timedelta(days=7):
        return PrintedWithin.DAYS_7

    return PrintedWithin.DAYS_30 if day > today - timedelta(days=30) else PrintedWithin.OLDER


def _today(model: ModelTraits, query: LibraryQuery) -> date:
    today = query.today or local_today()

    return query.demo_today or today if model.last_print_is_demo else today


def _has_size(model: ModelTraits, query: LibraryQuery) -> bool:
    size = model.longest_mm

    if query.sizes and size_class(size) not in query.sizes:
        return False

    if query.min_size_mm is None and query.max_size_mm is None:
        return True

    if size is None:
        return False

    is_large_enough = query.min_size_mm is None or size >= query.min_size_mm

    return is_large_enough and (query.max_size_mm is None or size <= query.max_size_mm)


def _has_part_count(model: ModelTraits, query: LibraryQuery) -> bool:
    if query.part_count is None:
        return True

    return (query.part_count is PartCount.SEVERAL) == (model.part_count > 1)


def _is_in_list(model: ModelTraits, query: LibraryQuery) -> bool:
    if query.archived_only:
        return model.is_archived

    return query.include_archived or not model.is_archived


@dataclass(frozen=True)
class Filter:
    """Something the owner can switch on and off. ``names`` are its fields of the query."""

    names: tuple[str, ...]
    rule: Rule

    def is_on(self, query: LibraryQuery) -> bool:
        return any(getattr(query, name) != _DEFAULTS[name] for name in self.names)

    def off(self, query: LibraryQuery) -> LibraryQuery:
        return replace(query, **{name: _DEFAULTS[name] for name in self.names})


_DEFAULTS: dict[str, Any] = {one.name: one.default for one in fields(LibraryQuery)}

# In the order of the filter panel.
FILTERS = (
    Filter(("materials",), _has_filament),
    Filter(("colours",), _has_filament),
    Filter(("sizes", "min_size_mm", "max_size_mm"), _has_size),
    Filter(("part_count",), _has_part_count),
    Filter(("tag_ids",), lambda model, query: model.tag_ids.issuperset(query.tag_ids)),
    Filter(("collection_ids", "without_collection"), _is_collected),
    Filter(("creators",), lambda model, query: is_chosen(model.creator, query.creators)),
    Filter(
        ("source_kinds",),
        lambda model, query: not query.source_kinds or model.source_kind in query.source_kinds,
    ),
    Filter(
        ("licence_groups",),
        lambda model, query: (
            not query.licence_groups or model.licence_group in query.licence_groups
        ),
    ),
    Filter(("fits",), lambda model, query: not query.fits or model.fit in query.fits),
    Filter(("printers",), _was_printed_on),
    Filter(("printed_within",), _was_printed_within),
    Filter(
        ("last_results",),
        lambda model, query: not query.last_results or model.last_result in query.last_results,
    ),
    Filter(
        ("favourites_only",),
        lambda model, query: model.is_favourite or not query.favourites_only,
    ),
)


def passing(models: Iterable[ModelTraits], query: LibraryQuery) -> list[ModelTraits]:
    """The models that pass every filter, in the given order. The words are looked at elsewhere."""
    rules = [one.rule for one in FILTERS if one.is_on(query)]

    return [
        model
        for model in models
        if _is_in_list(model, query)
        and (model.is_recent or not query.recent_only)
        and all(rule(model, query) for rule in rules)
    ]


def filter_of(name: str) -> Filter:
    return next(one for one in FILTERS if name in one.names)
