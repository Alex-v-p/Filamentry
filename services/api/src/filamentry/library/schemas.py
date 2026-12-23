"""Request and response bodies of the library's routes. Unknown values are null, never 0."""

from datetime import date
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, Field

from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.core.signals import Provenance
from filamentry.library.contracts import (
    FileRole,
    FitResult,
    PartKind,
    PrintOutcome,
    TagAppliedBy,
    TagState,
)


def _refuse_nul(value: str) -> str:
    """PostgreSQL cannot store or compare the NUL character."""
    if "\x00" in value:
        raise ValueError("Remove the invisible NUL character from this text.")

    return value


Text = Annotated[str, AfterValidator(_refuse_nul)]
Name = Annotated[Text, Field(min_length=1, max_length=300)]
ShortText = Annotated[Text, Field(max_length=300)]
LongText = Annotated[Text, Field(max_length=20_000)]
Url = Annotated[Text, Field(min_length=1, max_length=2000)]
Labels = Annotated[list[Name], Field(max_length=100)]
# Each label is applied to every chosen model, so one request stays short.
BulkLabels = Annotated[list[Name], Field(max_length=20)]
Quantity = Annotated[int, Field(ge=1, le=10_000)]


# Requests


class ModelCreate(BaseModel):
    name: Name
    description: LongText | None = None
    creator: ShortText | None = None
    origin: ShortText | None = None
    source_url: Url | None = None
    licence: ShortText | None = None
    attribution: LongText | None = None
    notes: LongText | None = None
    tags: Labels = []
    aliases: Labels = []
    collections: Labels = []


class ModelUpdate(BaseModel):
    """Replaces the editable values; ``version`` is the one that was read."""

    version: int
    name: Name
    description: LongText | None
    creator: ShortText | None
    origin: ShortText | None
    licence: ShortText | None
    attribution: LongText | None
    notes: LongText | None
    aliases: Labels
    collections: Labels


class FavouriteState(BaseModel):
    favourite: bool


class ArchivedState(BaseModel):
    archived: bool


class TagName(BaseModel):
    tag: Name


class TagLock(BaseModel):
    tag: Name
    locked: bool


class TagDecision(BaseModel):
    accept: bool


class BulkChange(BaseModel):
    model_ids: Annotated[list[UUID], Field(min_length=1, max_length=500)]
    add: BulkLabels = []
    remove: BulkLabels = []


class SourceWrite(BaseModel):
    url: Url
    label: ShortText | None = None


class PartCreate(BaseModel):
    name: Name
    quantity: Quantity = 1
    kind: PartKind = PartKind.NEEDED
    first_part_name: Name | None = None


class PartUpdate(BaseModel):
    version: int
    name: Name | None = None
    quantity: Quantity | None = None
    kind: PartKind | None = None
    archived: bool | None = None


class PartOrder(BaseModel):
    part_ids: list[UUID]


class PartMerge(BaseModel):
    into_part_id: UUID


class PartSplit(BaseModel):
    revision_ids: Annotated[list[UUID], Field(min_length=1)]
    name: Name
    first_part_name: Name | None = None


class RevisionCreate(BaseModel):
    label: Name
    notes: LongText | None = None
    fit: FitResult = FitResult.UNTESTED


class RevisionUpdate(BaseModel):
    version: int
    label: Name
    notes: LongText | None
    archived: bool


class PreferredState(BaseModel):
    preferred: bool


class FitCreate(BaseModel):
    verdict: FitResult
    note: LongText | None = None
    noted_on: date | None = None  # None: today in the owner's time zone
    attempt_id: UUID | None = None


# Responses


class Done(BaseModel):
    """The change is stored; read the model again for the new state."""

    id: UUID


class LinkMatch(BaseModel):
    model_id: UUID
    model_name: str
    url: str


class LinkMatches(BaseModel):
    matches: list[LinkMatch]


class ModelCreated(BaseModel):
    model_id: UUID
    part_id: UUID
    # Other models that already have the saved link. A warning, never a refusal.
    same_link: list[LinkMatch] = []


class SourceSaved(BaseModel):
    id: UUID
    # The model had this address already: the saved link and its label were kept.
    already_saved: bool = False
    same_link: list[LinkMatch] = []


class BulkDone(BaseModel):
    models: int


class Size(BaseModel):
    """Millimetres."""

    x: Decimal
    y: Decimal
    z: Decimal


class BestRevision(BaseModel):
    part_id: UUID
    part_name: str | None
    revision_id: UUID
    revision_label: str
    fit: FitResult
    is_proven: bool


class PrintOut(BaseModel):
    attempt_id: UUID | None
    revision_id: UUID | None  # None: not everything on the plate is known
    outcome: PrintOutcome
    copies: int | None
    copies_good: int | None
    copies_failed: int | None
    finished_at: UtcInstant | None
    printer_name: str | None
    material: str | None
    colour_name: str | None
    grams: Grams | None
    grams_provenance: Provenance | None
    plate_grams: Grams | None
    duration_s: Seconds | None
    notes: str | None
    simulated: bool


class ModelSummary(BaseModel):
    id: UUID
    name: str
    collections: list[str]
    tags: list[str]
    favourite: bool
    archived: bool
    is_simple: bool
    proven: bool
    best_revisions: list[BestRevision]
    size_mm: Size | None
    preview_file_id: UUID | None  # stored file for /files/{id}/thumbnail
    has_files: bool
    link_only: bool
    print_count: int
    prints_with_unknown_contents: int  # part of ``print_count``
    last_print: PrintOut | None
    matched: dict[str, str]  # field -> the text that matched the search
    added_at: UtcInstant


class FacetCount(BaseModel):
    value: str
    count: int


class Facets(BaseModel):
    """Counts among the models that the current query and filters show."""

    total: int
    favourites: int
    recent: int
    archived: int
    proven: int
    tags: list[FacetCount]
    collections: list[FacetCount]
    creators: list[FacetCount]
    materials: list[FacetCount]
    colours: list[FacetCount]
    printers: list[FacetCount]
    fits: list[FacetCount]
    last_outcomes: list[FacetCount]


class TagOut(BaseModel):
    tag: str
    state: TagState
    proposal_id: UUID | None
    origin: str | None
    applied_by: TagAppliedBy | None


class SourceOut(BaseModel):
    id: UUID
    url: str
    label: str | None


class FileOut(BaseModel):
    id: UUID  # the reference: used for download
    stored_file_id: UUID  # used for preview and thumbnail
    revision_id: UUID | None
    display_name: str
    role: FileRole
    size_bytes: int
    sha256: str
    missing_since: UtcInstant | None
    size_mm: Size | None
    unit: str | None
    unit_provenance: Provenance | None
    parse_problem: str | None


class FitOut(BaseModel):
    id: UUID
    verdict: FitResult
    note: str | None
    noted_on: date
    attempt_id: UUID | None


class Copies(BaseModel):
    """Simulated prints are left out. A total is null while some print is unchecked or unknown."""

    good: int | None
    failed: int | None
    confirmed_good: int
    confirmed_failed: int
    prints_without_counts: int
    # Prints of this model where this revision may have been on the plate, but nobody knows.
    prints_with_unknown_contents: int
    simulated_prints: int


class RevisionOut(BaseModel):
    id: UUID
    part_id: UUID
    label: str
    notes: str | None
    fit: FitResult
    is_proven: bool
    is_preferred: bool
    is_best: bool
    archived: bool
    version: int
    added_at: UtcInstant
    fit_records: list[FitOut]
    files: list[FileOut]
    prints: list[PrintOut]
    copies: Copies


class PartOut(BaseModel):
    id: UUID
    name: str | None
    quantity: int
    kind: PartKind
    version: int
    is_proven: bool
    best_revision_id: UUID | None
    revisions: list[RevisionOut]


class ArchivedPart(BaseModel):
    id: UUID
    name: str | None
    quantity: int
    kind: PartKind
    version: int


class SameFile(BaseModel):
    """Another model that holds identical bytes. Never merged by the app."""

    model_id: UUID
    model_name: str
    collections: list[str]


class ModelDetail(BaseModel):
    id: UUID
    version: int
    name: str
    description: str | None
    creator: str | None
    origin: str | None
    licence: str | None
    attribution: str | None
    notes: str | None
    aliases: list[str]
    collections: list[str]
    tags: list[TagOut]
    sources: list[SourceOut]
    favourite: bool
    archived: bool
    is_simple: bool
    proven: bool
    suggested_part_name: str | None  # for naming the unnamed part when adding a second one
    parts: list[PartOut]
    archived_parts: list[ArchivedPart]
    files: list[FileOut]  # files of the whole model
    prints_with_unknown_contents: list[PrintOut]  # beside the prints of each revision
    same_file_as: list[SameFile]
    added_at: UtcInstant


class ComparedSide(BaseModel):
    revision_id: UUID
    part_name: str | None
    label: str
    notes: str | None
    fit: FitResult
    fit_note: str | None
    size_mm: Size | None
    materials: list[str]
    prints: list[PrintOut]


class Comparison(BaseModel):
    first: ComparedSide
    second: ComparedSide
    # Second minus first. Null when either size is unknown.
    size_difference_mm: Size | None
