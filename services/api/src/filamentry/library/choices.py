"""Every choice of the filters, with how many models it would leave (D1, "Filters")."""

from collections import Counter
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import replace
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.library.contracts import (
    NOT_PRINTED,
    UNKNOWN,
    WITHOUT_COLLECTION,
    Choice,
    FilterChoices,
    FitState,
    LibraryQuery,
    LicenceGroup,
    PartCount,
    PrintedWithin,
    ResultChoice,
    SizeClass,
    SourceKind,
    SuggestionOrigin,
    TagAppliedBy,
    TagState,
)
from filamentry.library.contracts_browse import TagChoice
from filamentry.library.filters import filter_of
from filamentry.library.models import Collection as CollectionRow
from filamentry.library.models import Tag, TagName
from filamentry.library.ranking import Library, ModelCache, open_library
from filamentry.library.text import fold
from filamentry.library.traits import NAME_ORDER, ModelTraits

type _Labels = Callable[[ModelTraits], Iterable[str | None]]


def filter_choices(
    session: Session,
    query: LibraryQuery,
    *,
    among: Collection[UUID] | None = None,
    cache: ModelCache | None = None,
) -> FilterChoices:
    """``among``: the models that pass the caller's own filters."""
    library = open_library(session, query, among=among, cache=cache)
    counter = _Counter(library)

    return FilterChoices(
        total=len(library.shown(library.passing()).models),
        materials=counter.of_labels(
            "materials", lambda model: [one.material for one in model.filaments] or [None]
        ),
        colours=counter.of_labels(
            "colours", lambda model: [one.colour_name for one in model.filaments] or [None]
        ),
        tags=_tag_choices(session, counter),
        collections=(
            *counter.of_rows(
                "collection_ids", _rows(session, CollectionRow.id, CollectionRow.name)
            ),
            Choice(WITHOUT_COLLECTION, WITHOUT_COLLECTION, counter.loose_models()),
        ),
        creators=counter.of_labels("creators", lambda model: [model.creator]),
        source_kinds=counter.of_codes("source_kinds", SourceKind),
        licence_groups=counter.of_codes("licence_groups", LicenceGroup),
        fits=counter.of_codes("fits", FitState),
        printers=counter.of_labels("printers", lambda model: model.printers or [NOT_PRINTED]),
        last_results=counter.of_codes("last_results", ResultChoice),
        printed_within=counter.of_codes("printed_within", PrintedWithin, is_single=True),
        sizes=counter.of_codes("sizes", SizeClass),
        part_counts=counter.of_codes("part_count", PartCount, is_single=True),
    )


def _tag_choices(session: Session, counter: _Counter) -> tuple[TagChoice, ...]:
    automatic = {
        (str(tag_id), origin)
        for tag_id, origin in session.execute(
            select(TagName.id, Tag.origin)
            .join(Tag, Tag.key == TagName.key)
            .where(Tag.applied_by == TagAppliedBy.AUTOMATIC, Tag.state == TagState.ACCEPTED)
            .distinct()
        )
    }
    choices = _most_first(counter.of_rows("tag_ids", _rows(session, TagName.id, TagName.label)))

    return tuple(
        TagChoice(
            choice.value,
            choice.label,
            choice.count,
            automatic_origin=(
                "ai"
                if (choice.value, SuggestionOrigin.AI) in automatic
                else "sample_ai"
                if (choice.value, SuggestionOrigin.SAMPLE_AI) in automatic
                else None
            ),
        )
        for choice in choices
    )


def _rows(session: Session, row_id: Any, label: Any) -> list[tuple[UUID, str]]:
    """The owner's own names, A to Z in Dutch order."""
    return [
        (found_id, name)
        for found_id, name in session.execute(
            select(row_id, label).order_by(label.collate(NAME_ORDER), row_id)
        )
    ]


def _most_first(choices: Sequence[Choice]) -> tuple[Choice, ...]:
    """By number of models, then as they were."""
    return tuple(sorted(choices, key=lambda choice: -choice.count))


class _Counter:
    """Counts what one choice of a filter leaves, with the other filters as they are."""

    def __init__(self, library: Library) -> None:
        self._library = library
        self._others: dict[str, list[ModelTraits]] = {}

    def of_labels(self, name: str, labels: _Labels) -> tuple[Choice, ...]:
        """Choices that come from the models themselves: most used first, "Unknown" last.

        A choice that is on stays in the list, also when no model has it any more.
        """
        spellings: dict[str, str] = {}
        in_list = [model for model in self._library.models if self._is_in_list(model)]

        for label in [
            *(label for model in in_list for label in labels(model)),
            *getattr(self._library.query, name),
        ]:
            spellings.setdefault(fold(label or UNKNOWN), label or UNKNOWN)

        # Kept apart, because they stand at the end: "Not printed yet", then "Unknown".
        last = [key for key in (NOT_PRINTED, UNKNOWN) if spellings.pop(key, None)]
        by_label = sorted(spellings.items(), key=lambda item: item[0])
        counts = None

        if self._library.matches is None and name in ("creators", "printers"):
            counts = Counter(
                key
                for model in self._without(name)
                for key in {fold(label or UNKNOWN) for label in labels(model)}
            )

        def count(label: str) -> int:
            return self._count(name, (label,)) if counts is None else counts[fold(label)]

        counted = [Choice(label, label, count(label)) for _, label in by_label]

        return (
            *_most_first(counted),
            *(Choice(key, key, count(key)) for key in last),
        )

    def of_rows(self, name: str, rows: Sequence[tuple[UUID, str]]) -> tuple[Choice, ...]:
        chosen = self._library.query.tag_ids if name == "tag_ids" else ()

        # Two tags mean that a model has both, so another tag comes on top of the chosen ones.
        return tuple(
            Choice(str(row_id), label, self._count(name, (*chosen, row_id)))
            for row_id, label in rows
        )

    def of_codes(
        self, name: str, codes: type[StrEnum], *, is_single: bool = False
    ) -> tuple[Choice, ...]:
        return tuple(
            Choice(code, code, self._count(name, code if is_single else (code,))) for code in codes
        )

    def loose_models(self) -> int:
        return self._count("without_collection", True)

    def _is_in_list(self, model: ModelTraits) -> bool:
        query = self._library.query

        return model.is_archived == query.archived_only or query.include_archived

    def _without(self, name: str) -> list[ModelTraits]:
        if name not in self._others:
            self._others[name] = self._library.passing(filter_of(name).off(self._library.query))

        return self._others[name]

    def _count(self, name: str, value: Any) -> int:
        one = filter_of(name)
        # Material and colour are about one filament, so their rule sees both choices.
        with_choice = replace(one.off(self._library.query), **{name: value})
        left = [model for model in self._without(name) if one.rule(model, with_choice)]

        return len(left) if self._library.matches is None else len(self._library.shown(left).models)
