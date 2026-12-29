"""Browsing the library: filters, order, search results and what helps while typing.

Other modules import these from ``contracts.py``.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID

# "Unknown" is a normal choice for a material, a colour, a maker and a printer.
UNKNOWN = "unknown"
# The choice "Not printed yet" of the printers.
NOT_PRINTED = "never"
# The choice "Not in a collection".
WITHOUT_COLLECTION = "none"

# "Recently opened" is this many models.
RECENTLY_OPENED = 30


# --- Choices ------------------------------------------------------------------------------------


class LibrarySort(StrEnum):
    """Each order has its own direction. Unknown stays last, also when it is turned round."""

    RELEVANCE = "relevance"  # only meaningful with search text
    RECENT = "recent"  # last opened first; never opened ones after them, newest first
    LAST_PRINTED = "last_printed"
    ADDED = "added"  # newest first
    UPDATED = "updated"
    NAME = "name"  # Dutch order, numbers by value


class FitState(StrEnum):
    """Every model has exactly one of these."""

    FITS = "fits"  # with several parts: every needed part has a revision that fits
    POOR_OR_FAILED = "poor_or_failed"  # nothing better so far
    NOT_CHECKED = "not_checked"


class PrintResult(StrEnum):
    """How a print ended, in the words of the result form."""

    GOOD = "good"
    PARTLY_GOOD = "partly_good"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class ResultChoice(StrEnum):
    """A ``PrintResult`` of the newest print, or no print at all."""

    GOOD = "good"
    PARTLY_GOOD = "partly_good"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"
    NEVER = "never"


class SizeClass(StrEnum):
    """The longest side of the largest part."""

    SMALL = "s"  # up to and including 50 mm
    MEDIUM = "m"  # up to and including 100 mm
    LARGE = "l"
    UNKNOWN = "unknown"


class SourceKind(StrEnum):
    OWN_DESIGN = "own_design"
    WEB_LINK = "web_link"
    FILE_ONLY = "file_only"  # a file, and nobody said where it came from
    UNKNOWN = "unknown"


class LicenceGroup(StrEnum):
    OWN_WORK = "own_work"
    CREDIT_MAKER = "credit_maker"
    NOT_FOR_SALE = "not_for_sale"
    UNKNOWN = "unknown"


class PartCount(StrEnum):
    ONE = "one"
    SEVERAL = "several"


class PrintedWithin(StrEnum):
    """Counted in local days, today included."""

    DAYS_7 = "7"
    DAYS_30 = "30"
    OLDER = "older"  # more than 30 days ago
    NEVER = "never"


# --- The question -------------------------------------------------------------------------------


@dataclass(frozen=True)
class UnconfirmedPrint:
    """A print of this model that ended and waits for the owner. For the filters "Last result",
    "Last printed" and "Printed on" it was printed, and nobody knows how it came out."""

    attempt_id: UUID
    model_id: UUID
    ended_at: datetime | None  # the latest moment at which it can have ended
    printer_name: str | None
    is_demo: bool


@dataclass(frozen=True)
class LibraryQuery:
    """The library's filters. The owner's screen, saved searches and AI use the same ones.

    Choices inside one filter widen the result, different filters narrow it. Two tags mean that a
    model has both. Names and IDs of the same kind are one filter.
    """

    text: str | None = None
    # Search for the words exactly as typed, without correcting typing mistakes.
    exact: bool = False

    # About the same filament: "PETG" and "Black" need black PETG.
    materials: tuple[str, ...] = ()
    colours: tuple[str, ...] = ()

    tags: tuple[str, ...] = ()
    tag_ids: tuple[UUID, ...] = ()
    collections: tuple[str, ...] = ()
    collection_ids: tuple[UUID, ...] = ()
    without_collection: bool = False
    creators: tuple[str, ...] = ()
    source_kinds: tuple[SourceKind, ...] = ()
    licence_groups: tuple[LicenceGroup, ...] = ()

    fits: tuple[FitState, ...] = ()
    printers: tuple[str, ...] = ()
    last_results: tuple[ResultChoice, ...] = ()
    printed_within: PrintedWithin | None = None

    sizes: tuple[SizeClass, ...] = ()
    # In millimetres, both ends included. A model of unknown size never matches these.
    min_size_mm: Decimal | None = None
    max_size_mm: Decimal | None = None
    part_count: PartCount | None = None

    favourites_only: bool = False
    recent_only: bool = False
    include_archived: bool = False
    archived_only: bool = False

    sort: LibrarySort | None = None  # None: relevance with text, otherwise recent
    reverse: bool = False

    # The day it is for ``printed_within``. The library doesn't know the clock of the recorded
    # demo, so the caller gives it. None: today, and for demo prints the same day as for others.
    today: date | None = None
    demo_today: date | None = None
    # What the library wasn't told yet; the caller knows it from the printer.
    unconfirmed: tuple[UnconfirmedPrint, ...] = ()

    @property
    def fit(self) -> tuple[FitState, ...]:
        """The old name of ``fits``. Goes when ``tests/test_ai_fakes.py`` reads the new one."""
        return self.fits


# --- The answer ---------------------------------------------------------------------------------


class ResultLayout(StrEnum):
    ONE = "one"  # the first model is one clear match, the others are related
    SEVERAL = "several"  # all of them have all the words
    SOME_WORDS = "some_words"
    NONE = "none"


@dataclass(frozen=True)
class TextRange:
    """Characters of a text: ``text[start:end]``."""

    start: int
    end: int


@dataclass(frozen=True)
class Reason:
    """Why a model matched: the text in which words were found, and where."""

    field: str  # name, alias, part, tag, material, notes, file, creator, source or licence
    text: str
    ranges: tuple[TextRange, ...]
    part_id: UUID | None = None


@dataclass(frozen=True)
class Correction:
    """A typed word that finds nothing, and the word that was searched instead."""

    typed: str
    used: str


@dataclass(frozen=True)
class SearchOutcome:
    layout: ResultLayout
    corrections: tuple[Correction, ...]
    # The fields the shown reasons are about, strongest first.
    matched_fields: tuple[str, ...]


@dataclass(frozen=True)
class Ranking:
    """The models that pass, in the asked order. ``search`` is None without search words."""

    model_ids: tuple[UUID, ...]
    # At most two per model, the strongest first.
    reasons: Mapping[UUID, tuple[Reason, ...]] = field(default_factory=dict)
    search: SearchOutcome | None = None


@dataclass(frozen=True)
class Choice:
    """One choice of a filter. ``value`` is what the query takes: a name, an ID or a code."""

    value: str
    label: str
    # How many models are left with this choice, while the other filters stay as they are.
    count: int


@dataclass(frozen=True)
class TagChoice(Choice):
    automatic_origin: Literal["ai", "sample_ai"] | None = None


@dataclass(frozen=True)
class FilterChoices:
    """Every choice of the library's own filters. What gives nothing is there with 0."""

    total: int  # with every filter as it is now
    materials: tuple[Choice, ...]
    colours: tuple[Choice, ...]
    tags: tuple[TagChoice, ...]
    collections: tuple[Choice, ...]
    creators: tuple[Choice, ...]
    source_kinds: tuple[Choice, ...]
    licence_groups: tuple[Choice, ...]
    fits: tuple[Choice, ...]
    printers: tuple[Choice, ...]
    last_results: tuple[Choice, ...]
    printed_within: tuple[Choice, ...]
    sizes: tuple[Choice, ...]
    part_counts: tuple[Choice, ...]


@dataclass(frozen=True)
class LibraryCounts:
    """The numbers of the contents list. Only ``archived`` counts archived models."""

    all_models: int
    favourites: int
    recently_opened: int
    archived: int
    tags: int


# --- Help while searching -----------------------------------------------------------------------


@dataclass(frozen=True)
class ModelSuggestion:
    model_id: UUID
    name: str
    is_demo: bool
    preview_file_id: UUID | None
    reason: Reason


@dataclass(frozen=True)
class NameSuggestion:
    id: UUID
    name: str
    ranges: tuple[TextRange, ...]
    models: int


@dataclass(frozen=True)
class Suggestions:
    """At most 4 models, 3 tags and 3 collections, each the best first."""

    models: tuple[ModelSuggestion, ...]
    tags: tuple[NameSuggestion, ...]
    collections: tuple[NameSuggestion, ...]


@dataclass(frozen=True)
class WithoutFilter:
    """What the same query finds when one filter goes."""

    filter: str  # the field of ``LibraryQuery``
    # Which tag, because two tags are two filters. None: the whole filter.
    value: str | None
    models: int


class SuggestionOrigin(StrEnum):
    AI = "ai"
    SAMPLE_AI = "sample_ai"  # canned output of the fake provider
    RULE = "rule"  # size, material or colours; works without AI


@dataclass(frozen=True)
class SuggestedTagMatch:
    """A suggested tag that says one of the words. It isn't a match until it is accepted."""

    proposal_id: UUID
    model_id: UUID
    model_name: str
    is_demo: bool
    tag: str
    origin: SuggestionOrigin
    is_sample: bool  # from the sample AI


@dataclass(frozen=True)
class ArchivedMatch:
    model_id: UUID
    model_name: str
    is_demo: bool


@dataclass(frozen=True)
class NearMisses:
    """What to offer when nothing was found. Tags and archived models ignore the filters."""

    without_filters: tuple[WithoutFilter, ...]
    without_any_filter: int
    suggested_tags: tuple[SuggestedTagMatch, ...]
    archived: tuple[ArchivedMatch, ...]  # at most 3


@dataclass(frozen=True)
class RecentSearch:
    id: UUID
    text: str


@dataclass(frozen=True)
class NameOffer:
    """Earlier words that found nothing, to add as another name of the model that was opened."""

    model_id: UUID
    text: str
