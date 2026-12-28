"""The parts of an answer, and the filters of the older proposals.

Every number, date and name in an answer is a part of its own that the app filled in. Text of a
model comes in through ``named_places`` only.
"""

from typing import Annotated

from pydantic import BaseModel, Field

from filamentry.ai.text import PlainText
from filamentry.core.quantities import Grams
from filamentry.library.contracts import (
    FitResult,
    FitState,
    LibraryQuery,
    PrintOutcome,
    ResultChoice,
)

# Filters come from the owner's screen and from a model reply, so both are bounded.
MAX_DURATION_S = 31 * 24 * 3600
SearchText = Annotated[PlainText, Field(max_length=500)]
Term = Annotated[PlainText, Field(max_length=100)]
Tags = Annotated[list[Term], Field(max_length=20)]

# The library's filter has one choice for "nothing better than a poor fit or a failure".
_FIT_STATES = {
    FitResult.FIT_CONFIRMED: FitState.FITS,
    FitResult.POOR_FIT: FitState.POOR_OR_FAILED,
    FitResult.FAILED: FitState.POOR_OR_FAILED,
    FitResult.UNTESTED: FitState.NOT_CHECKED,
}
_RESULTS = {
    PrintOutcome.SUCCESS: ResultChoice.GOOD,
    PrintOutcome.FAILED: ResultChoice.FAILED,
    PrintOutcome.CANCELLED: ResultChoice.CANCELLED,
    PrintOutcome.UNKNOWN: ResultChoice.UNKNOWN,
}


class LibraryFilter(BaseModel):
    """The library's filters as the owner sees and edits them."""

    text: SearchText | None = None
    tags: Tags = []
    collection: Term | None = None
    material: Term | None = None
    colour_name: Term | None = None
    printer_name: Term | None = None
    fit: FitResult | None = None
    last_outcome: PrintOutcome | None = None
    favourites_only: bool = False
    include_archived: bool = False

    def query(self) -> LibraryQuery:
        def chosen[T](value: T | None) -> tuple[T, ...]:
            return () if value is None else (value,)

        return LibraryQuery(
            text=self.text,
            tags=tuple(self.tags),
            collections=chosen(self.collection),
            materials=chosen(self.material),
            colours=chosen(self.colour_name),
            printers=chosen(self.printer_name),
            fits=chosen(_FIT_STATES[self.fit] if self.fit else None),
            last_results=chosen(_RESULTS[self.last_outcome] if self.last_outcome else None),
            favourites_only=self.favourites_only,
            include_archived=self.include_archived,
        )


class PlateFilter(BaseModel):
    material: Term | None = None
    colour_name: Term | None = None
    max_grams: Grams | None = None
    max_duration_s: Annotated[int, Field(ge=0, le=MAX_DURATION_S)] | None = None
