"""What the pages for adding files send and get: the draft, the questions and the outcome.

``ImportDraft`` is what the owner typed and chose. Everything else is worked out when asked, and
stored nowhere.
"""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from filamentry.core.pagination import Page
from filamentry.core.plan_schemas import FiguresEffectOut
from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.core.text import StorableText, VisibleName
from filamentry.imports.contracts import EstimateState
from filamentry.imports.contracts_adding import (
    Belongs,
    Device,
    DraftPurpose,
    FileRoleHere,
    PlatePlace,
    ProjectChoice,
    QuestionCode,
    ShapeMatch,
    ShapeRole,
    ShownStatus,
    WaitingFor,
)
from filamentry.imports.figure_schemas import EstimateVerdictOut, FilamentChoiceModel
from filamentry.imports.figures.facts import ShapeAnswer
from filamentry.imports.schemas import (
    ChannelIn,
    ChannelOut,
    FoundOut,
    PartChoiceIn,
    PartProposalOut,
)
from filamentry.library.contracts import PartKind

ShortName = Annotated[VisibleName, Field(max_length=120)]
Tag = Annotated[VisibleName, Field(max_length=40)]
# A half-typed value is saved too, so these may be empty.
Typed = Annotated[StorableText, Field(max_length=500)]
Copies = Annotated[int, Field(ge=0, le=99)]
Channel = Annotated[int, Field(ge=1, le=64)]

# What the page sends back as it got it. A slicer decides how long a name or number is.
PlateNumber = Annotated[StorableText, Field(max_length=200)]
PlateKey = Annotated[StorableText, Field(max_length=200)]
ObjectKey = Annotated[StorableText, Field(max_length=1000)]
OutcomeKey = Annotated[StorableText, Field(max_length=100)]

# More plates, files or shapes than any real project has.
_MAX_PLATES = 500
_MAX_FILES = 200
_MAX_SHAPES = 1000
_MAX_OBJECTS = 10_000
_MAX_FILAMENTS = 64

PlateKeys = Annotated[list[PlateKey], Field(max_length=_MAX_PLATES)]


class Strict(BaseModel):
    """Unknown fields are refused, so a typing mistake never looks saved."""

    model_config = ConfigDict(extra="forbid")


# --- The draft ------------------------------------------------------------------------------------


class PlateCopiesIn(Strict):
    part_id: UUID
    copies: Copies


class BelongsTo(Strict):
    """Which IDs count depends on ``kind``; the others are refused when the file is added."""

    kind: Belongs
    model_id: UUID | None = None
    revision_id: UUID | None = None
    part_id: UUID | None = None
    plate_id: UUID | None = None
    # For a new plate: what is on it. Not needed for a model with one part.
    contents: Annotated[list[PlateCopiesIn], Field(max_length=200)] = []


class ShapeRoleIn(Strict):
    """What one shape is. ``object_keys`` are those of its row in the question."""

    object_keys: Annotated[list[ObjectKey], Field(min_length=1, max_length=_MAX_OBJECTS)]
    role: ShapeRole
    part_id: UUID | None = None
    name: ShortName | None = None
    kind: PartKind = PartKind.NEEDED
    quantity: Annotated[int, Field(ge=1, le=10_000)] | None = None


class DraftPartIn(PartChoiceIn):
    """One part of the parts step."""

    object_keys: Annotated[list[ObjectKey], Field(max_length=_MAX_OBJECTS)]


class FileForPlateIn(Strict):
    """The plate of one sliced file, or of one plate in it."""

    import_id: UUID
    # Of the sliced file; left out for a .gcode, which has one plate and doesn't name it.
    sliced_plate: PlateNumber | None = None
    role: FileRoleHere
    # The number of the plate in the project.
    plate: PlateNumber | None = None
    # What is on a new plate, for a model with several parts.
    contents: Annotated[list[PlateCopiesIn], Field(max_length=200)] = []


class TypedEstimateIn(Strict):
    """ "Enter estimates" for one plate, by its number in the file."""

    plate: PlateKey
    channels: Annotated[list[ChannelIn], Field(max_length=_MAX_FILAMENTS)] = []
    not_used: Annotated[list[Channel], Field(max_length=_MAX_FILAMENTS)] = []
    duration_s: Annotated[Seconds, Field(gt=0)] | None = None
    grams_include_waste: bool | None = None


class RevisionWords(Strict):
    """How a new revision is called. ``use_now`` is the answer to "Use this one from now on".

    False: it is added beside the one in use. Null: the owner left the box as it was, so it comes
    into use unless he chose another one himself or another one fits.
    """

    label: ShortName | None = None
    note: Typed | None = None
    use_now: bool | None = None


class ImportDraft(Strict):
    """A field that isn't there was never touched, so the app fills it in from the file.

    ``null`` or an empty text is what the owner made of it.
    """

    name: Typed | None = None
    collection: Typed | None = None
    tags: Annotated[list[Tag], Field(max_length=50)] = []
    creator: Annotated[StorableText, Field(max_length=120)] | None = None
    licence: Annotated[StorableText, Field(max_length=120)] | None = None
    source_url: Annotated[StorableText, Field(max_length=2000)] | None = None
    description: Typed | None = None

    # The unit of an STL, which names none.
    unit: Literal["mm", "inch", "m"] | None = None
    # Files that were dropped with this one and stay behind.
    left_out_files: Annotated[list[UUID], Field(max_length=_MAX_FILES)] = []

    belongs_to: BelongsTo | None = None
    revision: RevisionWords | None = None
    # The parts step, for a new model.
    parts: Annotated[list[DraftPartIn], Field(max_length=_MAX_SHAPES)] = []
    one_part: bool = False
    # Per shape, for a model that is there.
    shapes: Annotated[list[ShapeRoleIn], Field(max_length=_MAX_SHAPES)] = []
    files: Annotated[list[FileForPlateIn], Field(max_length=_MAX_PLATES)] = []

    which_project: ProjectChoice | None = None
    shape_sliced: ShapeAnswer | None = None
    estimates: Annotated[list[TypedEstimateIn], Field(max_length=_MAX_PLATES)] = []
    # Plates (``PlateOutcomeOut.key``) for which the figures of the file are chosen, or the ones
    # that are there. A plate in neither follows the rule of the figures.
    use_new_figures: PlateKeys = []
    keep_figures: PlateKeys = []
    # Plates for which the owner said "I sliced the plate as it is now".
    ticks: PlateKeys = []


class DraftChangeIn(BaseModel):
    """Only the fields that changed. ``clear`` names those that the app fills in again."""

    version: int
    changes: ImportDraft
    clear: Annotated[list[str], Field(max_length=50)] = []

    # Here and not on ``TypedEstimateIn``: a draft that is stored already must still open.
    @field_validator("changes")
    @classmethod
    def typed_total_is_not_nothing(cls, changes: ImportDraft) -> ImportDraft:
        for typed in changes.estimates:
            used = [one.grams for one in typed.channels if one.channel not in typed.not_used]

            if used and all(grams == 0 for grams in used):
                raise ValueError("Leave the grams empty when you do not know them.")

        return changes


# --- Questions and outcomes -----------------------------------------------------------------------


class ChoiceOut(BaseModel):
    """One model, project, revision or plate that the file can belong to, best first."""

    kind: Belongs
    model_id: UUID
    model_name: str
    is_archived: bool = False
    is_demo: bool = False
    part_id: UUID | None = None
    part_name: str | None = None
    revision_id: UUID | None = None
    revision_label: str | None = None
    plate_id: UUID | None = None
    plate_number: str | None = None
    plate_name: str | None = None
    match: ShapeMatch | None = None
    reasons: list[str] = []


class ShapeRowOut(PartProposalOut):
    """One shape of the file, with the part it probably is."""

    revision_label: str | None = None  # of the part's revision in use
    is_same_shape: bool = False  # "Same as revision 1": no revision is added
    answer: ShapeRoleIn | None = None


class SlicedFileRowOut(BaseModel):
    import_id: UUID
    file_name: str
    sliced_plate: str | None
    # The number of the plate in the project, filled in when one clearly fits.
    best_guess: str | None
    reasons: list[str]
    answer: FileForPlateIn | None


class QuestionOut(BaseModel):
    """One question. ``is_required`` False: the file can be added without an answer."""

    code: QuestionCode
    is_required: bool
    # Which choice is filled in beforehand. Null: none, so the owner has to choose.
    suggested: BelongsTo | None = None
    choices: list[ChoiceOut] = []
    shapes: list[ShapeRowOut] = []
    files: list[SlicedFileRowOut] = []
    plates: list[str] = []  # ``PlateOutcomeOut.key`` of the plates it is about
    # For "Which one is your project now?": the file that is the project here.
    here_file_id: UUID | None = None


class FiguresOut(BaseModel):
    """What a plate has, or gets. Null grams or time: unknown."""

    total_grams: Grams | None
    channels: list[ChannelOut]
    duration_s: Seconds | None
    state: EstimateState


class PlateOutcomeOut(BaseModel):
    """What adding the file does to one plate."""

    key: str  # the ID of a plate that is there, or "new:" and its number
    plate_id: UUID | None
    number: str
    name: str
    is_in_file: bool
    place: PlatePlace
    before: FiguresOut | None
    after: FiguresOut | None
    # The verdict on the figures that the file brings; without those, on the ones in use.
    verdict: EstimateVerdictOut | None
    shape_not_checked: bool
    colour_change_waste: Literal["probably_missing"] | None
    for_filaments: list[FilamentChoiceModel] | None
    becomes_project: bool


class RevisionOutcomeOut(BaseModel):
    """A revision that the file adds, and which one its part uses afterwards."""

    part_name: str | None
    label: str
    is_new_part: bool
    is_in_use: bool
    in_use_label: str | None


class ReviewOut(BaseModel):
    """Everything a review page shows about where the file goes and what that does."""

    questions: list[QuestionOut]
    parts: list[PartProposalOut]  # for the parts step; empty for a file with one part
    plates: list[PlateOutcomeOut]
    revisions: list[RevisionOutcomeOut]
    can_save: bool
    waiting_for: list[WaitingFor]
    # Send it back when adding. Another outcome by then saves nothing.
    outcome_key: str
    # The project changed since the tick, so it was taken away.
    ticks_cleared: bool = False
    # Why it can't be added like this, such as ``model_archived``. Null: it can, or see
    # ``waiting_for``.
    problem_code: str | None = None
    # The row "Your plan", for the plates of the file that the accepted plan still has to start. It
    # isn't in ``outcome_key``: a plan that was accepted meanwhile refuses nothing (D3).
    plan: list[FiguresEffectOut] = []


# --- An import ------------------------------------------------------------------------------------


class FileOnItsWayOut(BaseModel):
    """A file that goes with the import: its sliced file, or a photo, note or CAD file."""

    id: UUID
    file_name: str
    size_bytes: int
    role: str
    status: ShownStatus


class ImportRowOut(BaseModel):
    """A row of "All imports". ``kind``: a turned-down file has no page of its own."""

    id: UUID
    version: int
    status: ShownStatus
    # What is asked. Null: nothing.
    question: QuestionCode | None
    file_name: str
    goes_with: list[FileOnItsWayOut]
    size_bytes: int | None
    found: FoundOut | None
    model_id: UUID | None
    device: Device | None
    folder_id: UUID | None
    is_demo: bool
    reason_code: str | None
    limit: int | None
    measured: int | None  # null: more than the limit, or not known
    created_at: UtcInstant
    finished_at: UtcInstant | None


class StatusCounts(BaseModel):
    all: int
    checking: int
    needs_you: int
    added: int
    turned_down: int


class ImportListOut(Page[ImportRowOut]):
    counts: StatusCounts
    waiting: int  # files that nobody has read yet
    checker_seen_at: UtcInstant | None  # null: the part that checks files never ran


class FilledInOut(BaseModel):
    """What the app fills in while the owner hasn't touched it."""

    name: str
    collection: str | None
    creator: str | None
    licence: str | None
    source_url: str | None
    description: str | None
    suggested_tags: list[str]


class ImportDetailOut(ImportRowOut):
    draft: ImportDraft
    filled_in: FilledInOut
    stored_file_id: UUID
    # Null while the file is still being read.
    review: ReviewOut | None
    # The one question to show now, from ``review.questions`` or about where the file belongs.
    next_question: QuestionOut | None


class AddIn(BaseModel):
    version: int
    outcome_key: OutcomeKey


class AddedOut(BaseModel):
    model_id: UUID
    revision_ids: list[UUID]
    # Whether "Undo" can still take it back, and until when.
    undo_until: UtcInstant | None


class ImportIdsIn(BaseModel):
    ids: Annotated[list[UUID], Field(min_length=1, max_length=200)]


class DiscardedOut(BaseModel):
    ids: list[UUID]
    undo_until: UtcInstant


# --- The page of a model --------------------------------------------------------------------------


class NewModelDraftIn(BaseModel):
    model_id: UUID
    purpose: DraftPurpose
    revision_id: UUID | None = None
    plate_id: UUID | None = None
    for_filament: Annotated[list[FilamentChoiceModel], Field(max_length=16)] | None = None


class DraftFileOut(BaseModel):
    id: UUID
    name: str
    state: ShownStatus
    problem_code: str | None
    type: str
    is_printable: bool
    # A model that has these bytes already.
    same_as: UUID | None


class ModelDraftOut(BaseModel):
    id: UUID
    model_id: UUID
    version: int
    draft: ImportDraft
    files: list[DraftFileOut]
    questions: list[QuestionOut]
    outcomes: list[PlateOutcomeOut]
    revisions: list[RevisionOutcomeOut]
    can_save: bool
    waiting_for: list[WaitingFor]
    outcome_key: str
    ticks_cleared: bool


class SaveModelDraftIn(BaseModel):
    version: int
    outcome_key: OutcomeKey
    revision: RevisionWords | None = None


class SavedDraftOut(BaseModel):
    model_id: UUID
    revision_ids: list[UUID]
    files: list[UUID]  # the references in the library
    plates: list[UUID]
