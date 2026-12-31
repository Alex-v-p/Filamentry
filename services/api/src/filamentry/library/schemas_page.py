"""The page of one model and Compare, as far as the library knows (D2). Codes and values only.

``catalogue`` adds what the other modules know, so these answers are part of the public contract
of the library.
"""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from filamentry.core.quantities import UtcInstant
from filamentry.library.contracts import (
    Filament,
    FitReason,
    FitResult,
    PartKind,
    RelatedAnswer,
    SizeOrigin,
    SizeUnit,
)
from filamentry.library.plain_text import LongText, Name, ShortText, WhatChanged
from filamentry.library.schemas import (
    ArchivedPart,
    Labels,
    PrintOut,
    SameFile,
    Size,
    SourceOut,
    TagOut,
)
from filamentry.library.schemas_browse import NamedItem

# --- Requests -----------------------------------------------------------------------------------

Side = Annotated[Decimal, Field(gt=0, le=10_000, allow_inf_nan=False)]


class MeasuredSides(BaseModel):
    """Millimetres. A side that wasn't measured is null."""

    x: Side | None = None
    y: Side | None = None
    z: Side | None = None


class FitForm(BaseModel):
    """ "Did it fit?" With "Not checked" everything else is ignored, and stays as it was stored."""

    version: int  # of the revision
    verdict: FitResult
    reasons: list[FitReason] = []
    other_reason: WhatChanged | None = None
    note: LongText | None = None  # the note of the revision
    noted_on: date | None = None  # null: today in the owner's time zone
    attempt_id: UUID | None = None
    measured_mm: MeasuredSides | None = None
    use_now: bool = False


class UnitForm(BaseModel):
    """ "Which unit is this file in?": a unit, or what the owner measured."""

    version: int  # of the revision
    choice: SizeUnit | None = None
    measured_mm: MeasuredSides | None = None
    also_revision_ids: Annotated[list[UUID], Field(max_length=500)] = []

    @model_validator(mode="after")
    def _one_answer(self) -> Self:
        if (self.choice is None) == (self.measured_mm is None):
            raise ValueError("Choose a unit, or enter what you measured.")

        return self


class ModelSizeForm(BaseModel):
    version: int  # of the model
    measured_mm: MeasuredSides | None  # null: unknown again


class DetailsForm(BaseModel):
    """The form "Edit", saved completely or not at all."""

    basis: str  # ``ModelHead.basis`` when the form was filled
    name: Name
    description: LongText | None
    creator: ShortText | None
    licence: ShortText | None
    notes: LongText | None
    other_names: Labels
    collections: Labels
    tags: Labels
    # Left out when the model has several links; null or empty removes the one there is.
    link: Annotated[str, Field(max_length=2000)] | None = None


class RelatedForm(BaseModel):
    answer: RelatedAnswer


class OwnTagsForm(BaseModel):
    own_tags_only: bool


class LinkState(BaseModel):
    is_working: bool


# --- Size, fit and material ---------------------------------------------------------------------


class SizeOut(BaseModel):
    """Every size is in millimetres. ``value`` is what Size, search and Compare use."""

    value: Size | None  # null: unknown
    origin: SizeOrigin | None
    set_at: UtcInstant | None  # when the owner set the unit or measured it
    per_plate: list[Size]  # only of a file with several plates; ``value`` is the largest
    in_file: Size | None  # only when the owner's own size counts instead
    in_file_origin: SizeOrigin | None
    measured: MeasuredSides | None
    file_numbers: Size | None  # as they stand in the file, without a unit
    mm_per_unit: Decimal | None  # for the 3D view, whose coordinates are those of the file
    file_has_unit: bool


class RevisionStatus(StrEnum):
    """The status on a card, the first that applies (D2, "Fit result")."""

    FITS = "fits"
    POOR_FIT = "poor_fit"
    PRINT_FAILED = "print_failed"
    NOT_CHECKED = "not_checked"


class FitAnswer(BaseModel):
    """What was saved with "Did it fit?", also while the answer is "Not checked"."""

    verdict: FitResult
    reasons: list[FitReason]
    other_reason: str | None
    noted_on: date
    attempt_id: UUID | None  # the print it was tried on
    note: str | None  # what was written with the verdict, apart from the note of the revision


class MaterialOrigin(StrEnum):
    SLICER = "slicer"
    PRINT_OF_REVISION = "print_of_revision"
    PRINT_OF_MODEL = "print_of_model"
    ENTERED = "entered"  # nothing was sliced or printed; the owner said it


class MaterialOut(BaseModel):
    filaments: list[Filament]
    origin: MaterialOrigin
    # Of the print it comes from: "From the failed print of r1".
    revision_label: str | None = None
    print_failed: bool = False


# --- The page -----------------------------------------------------------------------------------


class DescriptionOrigin(BaseModel):
    """The description is a suggestion of AI that the owner accepted and hasn't edited since."""

    proposal_id: UUID | None
    accepted_at: UtcInstant
    # A revision, a fit result or a print was added after it was accepted.
    is_out_of_date: bool


class RelatedModel(BaseModel):
    model_id: UUID
    model_name: str
    is_archived: bool


class ModelHead(BaseModel):
    id: UUID
    version: int
    basis: str  # of the form "Edit", which sends it back
    name: str
    description: str | None
    description_origin: DescriptionOrigin | None
    notes: str | None
    creator: str | None
    origin: str | None
    licence: str | None
    attribution: str | None
    other_names: list[str]
    collections: list[NamedItem]
    tags: list[TagOut]  # in the order in which they were added, the suggested ones behind them
    own_tags_only: bool
    links: list[SourceOut]
    related: list[RelatedModel]
    same_file: list[SameFile]
    is_favourite: bool
    is_archived: bool
    is_demo: bool
    is_simple: bool  # one part, which no screen mentions
    added_at: UtcInstant
    # The part of a simple model, for adding a revision.
    only_part_id: UUID | None


class RevisionCard(BaseModel):
    id: UUID
    part_id: UUID
    label: str
    note: str | None
    version: int
    added_at: UtcInstant
    is_in_use: bool
    status: RevisionStatus
    fit: FitAnswer | None
    size: SizeOut
    # Confirmed prints. A partly good one counts as good.
    prints: int
    prints_good: int
    prints_failed: int
    prints_cancelled: int
    # Of the last confirmed print. Null: that print doesn't say, or there is none.
    last_print_material: str | None
    has_file: bool
    # The file for the 3D view, and the stored bytes that its preview is made of.
    view_file_id: UUID | None
    view_stored_file_id: UUID | None
    # Which one the rule brings into use when this one is deleted.
    in_use_after_deleting: str | None
    delete_refusal: str | None  # a code: why it can't be deleted


class PartRow(BaseModel):
    """One part of a model with several. Its status follows from its confirmed prints."""

    id: UUID
    name: str | None
    quantity: int
    kind: PartKind
    version: int
    in_use: UUID | None
    in_use_label: str | None
    owner_chose: bool
    status: RevisionStatus
    good_pieces: int | None  # null: not known of every print
    last_result: str | None = None
    failed_prints: int
    has_unknown_prints: bool  # it may have been on a plate of which the parts aren't known
    filaments: list[Filament] | None  # the owner's defaults
    shares_colour: bool
    next_revision_label: str


class PartsBlock(BaseModel):
    parts: list[PartRow]
    removed: list[ArchivedPart]


class LibraryModelPage(BaseModel):
    """Everything the page shows that only the library knows."""

    model: ModelHead
    shown: UUID | None  # null: no revision, or a model with several parts without ``rev``
    in_use: UUID | None  # null for a model with several parts, where every part has its own
    owner_chose: bool
    rev_missing: bool  # the address names a revision that isn't there
    revisions: Sequence[RevisionCard]  # the one in use first, then the newest first
    size: SizeOut | None  # of the shown revision, or typed for a model without one
    # Without what the slicer files of the plates say.
    material: MaterialOut | None
    parts: PartsBlock | None  # null for a simple model
    next_revision_label: str | None  # null for a model with several parts
    has_good_print: bool


# --- Files --------------------------------------------------------------------------------------


class FileKind(StrEnum):
    """What the page shows a file as, from its name; what it holds was decided when it was read."""

    PROJECT = "3mf"
    SLICED = "gcode_3mf"
    GCODE = "gcode"
    STL = "stl"
    PICTURE = "picture"  # JPG, PNG or WebP: opens large
    PICTURE_WITHOUT_VIEW = "picture_without_view"  # HEIC and SVG: a click downloads it
    OTHER = "other"


class FileState(StrEnum):
    READY = "ready"
    MISSING = "missing"  # gone from its watched folder; the copy in the library is still there
    NOT_READ = "not_read"  # kept, but nothing could be read from it


class LibraryFileRow(BaseModel):
    id: UUID  # for download, picture, renaming and moving
    stored_file_id: UUID  # for preview and thumbnail
    name: str
    kind: FileKind
    can_print_or_slice: bool  # these stand first, together
    revision_id: UUID | None  # null: of the whole model
    revision_label: str | None
    part_name: str | None
    added_at: UtcInstant
    size_bytes: int
    is_cover: bool
    state: FileState
    missing_since: UtcInstant | None
    problem: str | None  # why it couldn't be read
    watched_path: str | None  # inside the watched folder; null: uploaded
    same_file: list[SameFile]  # other models with exactly the same bytes


# --- Compare ------------------------------------------------------------------------------------


class ComparedRevision(BaseModel):
    model_id: UUID
    model_name: str
    part_name: str | None
    revision_id: UUID
    label: str
    is_in_use: bool
    note: str | None
    status: RevisionStatus
    reasons: list[FitReason]
    size: SizeOut
    material: MaterialOut | None
    last_good_print: PrintOut | None
    view_stored_file_id: UUID | None


class ComparedSides(BaseModel):
    first: ComparedRevision
    second: ComparedRevision
