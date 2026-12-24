"""Bodies of the routes for browsing: one model of the list, how it stands, and searching."""

from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.core.pagination import Page
from filamentry.core.quantities import UtcInstant
from filamentry.library.contracts import (
    Filament,
    FitResult,
    LicenceGroup,
    PartKind,
    PrintResult,
    Reason,
    SearchOutcome,
    SizeMm,
    SourceKind,
)
from filamentry.library.old_answers import OldSummary
from filamentry.library.plain_text import Text
from filamentry.library.saved_filters import LONGEST_SEARCH
from filamentry.library.schemas import PrintOut, SameFile


class NamedItem(BaseModel):
    id: UUID
    name: str


class TroubleKind(StrEnum):
    FAILED = "failed"
    POOR_FIT = "poor_fit"


class Trouble(BaseModel):
    """The newest revision that failed or fits poorly, while nothing newer made up for it."""

    kind: TroubleKind
    revision_id: UUID
    revision_label: str
    # The newest revision that came after it and wasn't tested. None: there is no newer one.
    next_revision_label: str | None


class AvoidRevision(BaseModel):
    """A revision that failed or fits poorly, also when a newer one fits (D1, "Avoid")."""

    part_name: str | None  # None: the model has one part
    revision_label: str
    kind: TroubleKind
    note: str | None  # the owner's words, cut to one short line; None: he wrote none
    # False: the note is the revision's own, which may not say what was wrong.
    note_says_why: bool


class PartStandingOut(BaseModel):
    """One part with its revision in use, by the rule of D2."""

    part_id: UUID
    part_name: str | None
    kind: PartKind
    quantity: int
    revision_id: UUID | None  # None: the part has no revision yet
    revision_label: str | None
    fit: FitResult | None
    has_failed: bool  # the revision in use failed, and that isn't over
    is_printed: bool  # at least one good piece of the revision in use
    trouble: Trouble | None  # of any revision of the part


class ModelStanding(BaseModel):
    """Facts for the status line of a tile (D1, "Tile"). The page makes the words.

    Only needed parts count, each with its own revision in use. Prints that wait for an answer
    aren't here, because the library only learns about confirmed ones.
    """

    needed_parts: int
    in_use: list[PartStandingOut]
    parts_fitting: int
    parts_failed: int
    parts_poor_fit: int
    parts_printed: int
    # Every needed part is printed, but not as often as one model needs.
    pieces_missing: bool
    # Good or partly good prints of which the parts, or how many were good, aren't known.
    plates_unknown_contents: int
    # The parts of a failed print aren't known, and there is no newer good print.
    failed_unknown_contents: bool
    good_prints: int
    demo_prints: int  # part of ``good_prints``
    last_result: PrintResult | None  # None: never printed
    has_file: bool
    unreadable_file: bool
    has_holes: bool | None  # None: not checked
    same_file_as: list[SameFile]  # only models that were there before this one


class PreviewState(StrEnum):
    READY = "ready"
    MAKING = "making"
    FAILED = "failed"
    UNREADABLE = "unreadable"
    LINK_ONLY = "link_only"
    NO_FILE = "no_file"
    NO_PREVIEW = "no_preview"  # files of a kind that has none


class ModelSummary(OldSummary):
    id: UUID
    name: str
    is_demo: bool
    collections: list[NamedItem]  # A to Z
    tags: list[str]
    # So that the copy on the owner's device finds a model by them too.
    other_names: list[str] = Field(default_factory=list)
    favourite: bool
    archived_at: UtcInstant | None
    added_at: UtcInstant
    last_opened_at: UtcInstant | None
    creator: str | None
    source_kind: SourceKind
    licence_group: LicenceGroup

    is_simple: bool
    proven: bool
    standing: ModelStanding
    # Of the needed parts, the newest first and only a few. Apart from the trouble of a tile.
    avoid: list[AvoidRevision] = Field(default_factory=list)
    # How many of the one part a build needs, when that is 2 or more.
    set_quantity: int | None
    # Revisions with a file that aren't archived. None for a model with several parts.
    revisions_with_file: int | None

    # What the needed parts are printed in, in slicer order. Empty: unknown.
    filaments: list[Filament]
    size_mm: SizeMm | None  # None: unknown, or a model with several parts

    preview_state: PreviewState
    preview_file_id: UUID | None  # stored file for /files/{id}/thumbnail
    last_print: PrintOut | None
    reasons: list[Reason]  # why it matched the search words


class ModelList(Page[ModelSummary]):
    search: SearchOutcome | None  # None without search words


class SearchText(BaseModel):
    text: Annotated[Text, Field(min_length=1, max_length=LONGEST_SEARCH)]


class NameDecline(SearchText):
    model_id: UUID


class ModelOpened(BaseModel):
    # The words of the search whose results it was opened from.
    search_text: Annotated[Text, Field(max_length=LONGEST_SEARCH)] | None = None
