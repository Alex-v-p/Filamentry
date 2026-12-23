"""The filters as a request gives them, and as a saved search remembers them."""

from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from filamentry.core.quantities import Grams
from filamentry.library.contracts import (
    FitState,
    LibraryQuery,
    LibrarySort,
    LicenceGroup,
    PartCount,
    PrintedWithin,
    ResultChoice,
    SizeClass,
    SourceKind,
)
from filamentry.library.plain_text import Text

LONGEST_SEARCH = 200

ChosenText = Annotated[Text, Field(min_length=1, max_length=300)]
Millimetres = Annotated[Decimal, Field(gt=0, le=10_000, max_digits=6, decimal_places=1)]


class SpoolScope(StrEnum):
    """Which filament "Fits filament on hand" may count on."""

    FREE = "free"
    ALL = "all"


class EstimateChoice(StrEnum):
    SLICER = "slicer"
    ENTERED = "entered"
    NONE = "none"


class SavedSort(StrEnum):
    """The orders of the library, and the one that needs the grams of the plates."""

    RELEVANCE = "relevance"
    RECENT = "recent"
    LAST_PRINTED = "last_printed"
    ADDED = "added"
    NAME = "name"
    LEAST_FILAMENT = "least_filament"


class LibraryFilters(BaseModel):
    """The filters that the library answers itself; see ``LibraryQuery`` for what they mean."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: Annotated[Text, Field(max_length=LONGEST_SEARCH)] | None = None
    exact: bool = False

    materials: tuple[ChosenText, ...] = ()
    colours: tuple[ChosenText, ...] = ()
    tag_ids: tuple[UUID, ...] = ()
    collection_ids: tuple[UUID, ...] = ()
    without_collection: bool = False
    creators: tuple[ChosenText, ...] = ()
    source_kinds: tuple[SourceKind, ...] = ()
    licence_groups: tuple[LicenceGroup, ...] = ()

    fits: tuple[FitState, ...] = ()
    printers: tuple[ChosenText, ...] = ()
    last_results: tuple[ResultChoice, ...] = ()
    printed_within: PrintedWithin | None = None

    sizes: tuple[SizeClass, ...] = ()
    min_size_mm: Millimetres | None = None
    max_size_mm: Millimetres | None = None
    part_count: PartCount | None = None

    favourites_only: bool = False
    reverse: bool = False

    def _values(self) -> dict[str, Any]:
        """The fields that ``LibraryQuery`` has too, except the order."""
        shared = LibraryQuery.__dataclass_fields__.keys() & type(self).model_fields.keys()

        return {name: getattr(self, name) for name in shared - {"sort"}}


class LibraryView(LibraryFilters):
    """What the address of a library list says."""

    recent_only: bool = False
    include_archived: bool = False
    archived_only: bool = False
    sort: LibrarySort | None = None

    def query(self) -> LibraryQuery:
        return LibraryQuery(**self._values(), sort=self.sort)


class SavedFilters(LibraryFilters):
    """A saved search. The library doesn't know spools, plates and grams.

    It keeps ``fits_on_hand``, ``loaded_only``, ``max_grams``, ``estimates`` and the order by
    filament for the module that does.
    """

    fits_on_hand: SpoolScope | None = None
    loaded_only: bool = False
    max_grams: Annotated[Grams, Field(gt=0, le=10_000)] | None = None
    estimates: tuple[EstimateChoice, ...] = ()
    sort: SavedSort | None = None

    def query(self) -> LibraryQuery:
        """The part that the library itself can answer."""
        by_filament = self.sort in (None, SavedSort.LEAST_FILAMENT)

        return LibraryQuery(
            **self._values(), sort=None if by_filament else LibrarySort(str(self.sort))
        )

    def used_names(self) -> set[UUID]:
        """The tags and collections in it."""
        return {*self.tag_ids, *self.collection_ids}
