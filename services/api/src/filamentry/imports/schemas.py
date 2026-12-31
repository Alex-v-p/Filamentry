"""Request and response shapes of the imports routes."""

from decimal import Decimal
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from filamentry.core.plan_schemas import FiguresEffectOut
from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.core.signals import Provenance
from filamentry.core.text import StorableText, VisibleName, visible_text
from filamentry.imports.attaching import QuestionKind
from filamentry.imports.contracts import (
    EstimateOrigin,
    EstimateState,
    FiguresPlace,
    ImportStatus,
    PlateReadiness,
)
from filamentry.imports.decisions import RevisionAction
from filamentry.imports.figure_schemas import (
    ComparedValueOut,
    EstimateConflictOut,
    EstimateVerdictOut,
    FiguresChoiceOut,
    FigureSummaryOut,
    FilamentChoiceModel,
    FromAttributes,
    PlateProjectOut,
    ProjectQuestionOut,
    SliceFirstOut,
)
from filamentry.imports.grouping import Confidence, PartChange, ReasonCode
from filamentry.imports.manual import MAX_DURATION_S
from filamentry.imports.part_purpose import PurposeFrom
from filamentry.imports.watched_disk import FolderState
from filamentry.imports.watched_subfolder_answers import SubfolderAnswer
from filamentry.imports.watched_subfolders import SubfolderState
from filamentry.library.contracts import PartKind

# What the owner types. Names that come from files are only shown, so they aren't checked again.
Name = Annotated[VisibleName, Field(min_length=1, max_length=200)]
Copies = Annotated[int, Field(ge=1, le=10_000)]


class ParseProblemOut(FromAttributes):
    code: str
    message: str


class FoundOut(BaseModel):
    """What the file held. Unknown figures are counted, never added as zero. Null: none is known."""

    kind: str
    plates: int
    known_grams: Grams | None
    plates_without_grams: int
    known_duration_s: Seconds | None
    plates_without_duration: int
    problems: list[ParseProblemOut]
    metadata: dict[str, str]


class ProjectCandidateOut(FromAttributes):
    project_id: UUID
    model_id: UUID
    display_name: str
    score: float
    reasons: list[str]


class ReasonOut(BaseModel):
    code: ReasonCode
    count: int


class PartProposalOut(BaseModel):
    name: str
    quantity: int
    kind: PartKind
    # Set when ``kind`` is only suggested, from the name of the part or of its plate.
    kind_from: PurposeFrom | None = None
    object_keys: list[str]
    object_names: list[str]
    existing_part_id: UUID | None
    change: PartChange
    confidence: Confidence
    reasons: list[ReasonOut]


class PlateChoiceOut(BaseModel):
    """A plate a plain G-code file could be. Reasons are codes."""

    plate_id: UUID
    slicer_plate_id: str
    name: str
    reasons: list[str]


class QuestionOut(BaseModel):
    """What the owner has to decide. Which fields are filled depends on ``kind``."""

    kind: QuestionKind
    model_id: UUID | None = None
    project_id: UUID | None = None
    candidates: list[ProjectCandidateOut] = []
    part_ids: list[UUID] = []
    parts: list[PartProposalOut] = []
    plate_id: UUID | None = None  # the best guess, when there is one
    plates: list[PlateChoiceOut] = []
    first_part_name: str | None = None  # suggested for the unnamed part before a second one


class ImportOut(BaseModel):
    id: UUID
    version: int
    batch_id: UUID
    source: str
    file_name: str
    size_bytes: int
    role: str
    status: ImportStatus
    model_id: UUID | None
    revision_id: UUID | None
    duplicate_of_id: UUID | None
    project_id: UUID | None
    parts_not_in_file: list[UUID]
    reason_code: str | None
    reason: str | None
    found: FoundOut | None
    question: QuestionOut | None
    created_at: UtcInstant
    finished_at: UtcInstant | None


class RejectedFileOut(BaseModel):
    file_name: str
    code: str
    detail: str


class UploadOut(BaseModel):
    batch_id: UUID | None
    records: list[ImportOut]
    rejected: list[RejectedFileOut]


class UploadResult(BaseModel):
    """What a repeated upload with the same key gets back."""

    record_ids: list[UUID]


class CreatedId(BaseModel):
    """What a repeated create with the same key gets back."""

    id: UUID


class VersionedAnswer(BaseModel):
    version: int


class BelongsToIn(VersionedAnswer):
    """A plate, a project, or an existing model; with none, a new model."""

    project_id: UUID | None = None
    model_id: UUID | None = None
    plate_id: UUID | None = None
    new_model_name: Name | None = None


class RevisionAnswerIn(VersionedAnswer):
    action: RevisionAction
    part_ids: list[UUID] = []
    part_name: Name | None = None
    existing_part_name: Name | None = None  # for a simple model's unnamed part


class PartChoiceIn(BaseModel):
    name: Name
    # Left out: an existing part stays as it is, a new one is one needed copy.
    quantity: Copies | None = None
    kind: PartKind | None = None
    object_keys: list[str]
    existing_part_id: UUID | None = None


class PartsAnswerIn(VersionedAnswer):
    one_part: bool = False
    parts: list[PartChoiceIn] = []


class ProjectPartsIn(BaseModel):
    parts: Annotated[list[PartChoiceIn], Field(min_length=1)]


class ChannelIn(BaseModel):
    channel: Annotated[int, Field(ge=1, le=64)]
    material: StorableText | None = None
    colour_name: StorableText | None = None
    colour_hex: Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")] | None = None
    grams: Grams | None = None

    # Spaces name no filament: stored as unknown, never as a material that nothing matches.
    @field_validator("material", "colour_name")
    @classmethod
    def blank_is_unknown(cls, value: str | None) -> str | None:
        return visible_text(value)


class FilamentNameIn(ChannelIn):
    grams: None = None  # the figures are not changed by naming a filament


class FilamentNamesIn(BaseModel):
    channels: Annotated[list[FilamentNameIn], Field(min_length=1, max_length=64)]


class ChannelOut(FromAttributes):
    channel: int
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    grams: Grams | None


class PlateContentModel(FromAttributes):
    revision_id: UUID
    copies: Copies
    channels: list[int] | None = None  # None: which materials this part uses is not known


class EstimateIn(BaseModel):
    channels: list[ChannelIn] = []
    total_grams: Grams | None = None
    duration_s: Annotated[int, Field(gt=0, le=MAX_DURATION_S)] | None = None

    @field_validator("total_grams")
    @classmethod
    def total_is_not_nothing(cls, value: Decimal | None) -> Decimal | None:
        if value == 0:
            raise ValueError("Leave the grams empty when you do not know them.")

        return value

    @field_validator("channels")
    @classmethod
    def some_filament_is_used(cls, value: list[ChannelIn]) -> list[ChannelIn]:
        """A single filament of several can be unused, so 0 g of that one is a figure."""
        if value and all(channel.grams == 0 for channel in value):
            raise ValueError("Leave the grams empty when you do not know them.")

        return value


class ManualEstimateIn(EstimateIn):
    patch: bool | None = None
    # Channels that these figures leave out, which is not the same as unknown grams.
    not_used: Annotated[list[Annotated[int, Field(ge=1)]], Field(max_length=16)] = []
    # Another filament than the plate has. Null: the plate's own.
    for_filaments: (
        Annotated[list[FilamentChoiceModel], Field(min_length=1, max_length=16)] | None
    ) = None
    # "Do the grams include filament flushed between colours?" Null: don't know.
    grams_include_waste: bool | None = None

    @model_validator(mode="after")
    def what_is_left_out_is_named(self) -> Self:
        if not self.patch and not set(self.not_used) <= {
            channel.channel for channel in self.channels
        }:
            raise ValueError("A colour that is not used has to be one of the colours.")

        return self


class PlateIn(EstimateIn):
    model_id: UUID
    name: Name
    contents: list[PlateContentModel] = []
    slicer_plate_id: Annotated[StorableText, Field(max_length=20)] | None = None

    @field_validator("slicer_plate_id")
    @classmethod
    def blank_is_no_number(cls, value: str | None) -> str | None:
        return visible_text(value)


class PlateContentsIn(VersionedAnswer):
    contents: list[PlateContentModel]


class PlateOut(FromAttributes):
    plate_id: UUID
    version: int
    slicer_project_id: UUID | None
    model_file_id: UUID | None
    estimate_id: UUID | None
    model_id: UUID
    contents: list[PlateContentModel]
    unassigned_objects: list[str]
    contents_known: bool
    holds_older_version: bool
    slicer_plate_id: str
    name: str
    channels: list[ChannelOut]
    total_grams: Grams | None
    duration_s: Seconds | None
    estimate_provenance: Provenance | None
    estimate_stale: bool
    grams_include_waste: bool | None
    readiness: PlateReadiness
    slice_id: UUID | None
    printer_model: str | None
    nozzle_mm: str | None
    conflicts: list[EstimateConflictOut]
    # Null: the plate has no figures.
    state: EstimateVerdictOut | None
    shape_not_checked: bool
    estimate_origin: EstimateOrigin | None
    colour_change_waste: Literal["probably_missing"] | None
    beside: list[FigureSummaryOut]
    project: PlateProjectOut | None
    slice_first: SliceFirstOut | None
    project_questions: list[ProjectQuestionOut]
    choices: list[FiguresChoiceOut]
    replaced_changes: list[ComparedValueOut]
    # The row "Your plan": what these figures mean for what is reserved. Null: the accepted plan
    # has no print of this plate that still has to start.
    plan: FiguresEffectOut | None


class TotalsOut(FromAttributes):
    """Figures that don't count are unknown. Null: nothing is known."""

    known_grams: Grams | None
    plates_without_grams: int
    known_duration_s: Seconds | None
    plates_without_duration: int
    complete: bool


class ModelPlatesOut(BaseModel):
    plates: list[PlateOut]
    totals: TotalsOut


class EstimateOut(BaseModel):
    id: UUID
    source: Provenance
    channels: list[ChannelOut]
    total_grams: Grams | None
    duration_s: Seconds | None
    conflicts: list[EstimateConflictOut]
    # In use on the plate, whether it counts or not.
    current: bool
    # Null: another set took its place, or its file moved away.
    place: FiguresPlace | None
    state: EstimateState | None
    created_at: UtcInstant


# Also a response, with names from files. ``accept_preview`` checks the names that the owner typed.
class GroupModel(FromAttributes):
    name: Annotated[StorableText, Field(min_length=1, max_length=200)]
    paths: Annotated[list[str], Field(min_length=1)]


class PreviewOut(BaseModel):
    groups: list[GroupModel]


class AcceptPreviewIn(BaseModel):
    # None accepts the proposal as it is.
    groups: list[GroupModel] | None = None


class AcceptPreviewOut(BaseModel):
    accepted_files: int


class WatchedSubfolderOut(BaseModel):
    """A share inside the watched folder that waits. ``other_disk``: "Part of it is on another
    disk"; every other state: "Part of it is offline". "Try again" is a new scan.
    """

    path: str  # inside the watched folder
    state: SubfolderState
    state_since: UtcInstant | None
    # Goes back with the answer. ``other_disk`` takes "use_folder", ``empty`` takes "empty",
    # ``gone`` takes "gone" and ``unreachable`` takes none.
    question_id: UUID | None


class WatchedOut(BaseModel):
    """``other_disk`` waits for the owner's answer (``trust-root``); "try again" is a new scan."""

    name: str  # of the folder itself, never where it is on the server
    state: FolderState
    state_since: UtcInstant | None  # how long it has been out of reach, or on another disk
    # Goes back with the answer about another disk. Every other disk is a new question.
    disk_question_id: UUID | None
    # Empty while the whole folder is out of reach or on another disk: only that question counts.
    subfolders: list[WatchedSubfolderOut]
    last_scan_at: UtcInstant | None
    last_successful_scan_at: UtcInstant | None
    preview_accepted_at: UtcInstant | None
    proposed_files: int
    missing_files: list[str]
    duplicate_files: list[str]
    skipped: list[str]


class SubfolderAnswerIn(BaseModel):
    question_id: UUID
    answer: SubfolderAnswer


class TrustFolderIn(BaseModel):
    disk_question_id: UUID


class WatchedPlaceOut(FromAttributes):
    id: UUID
    path: str


class MissingFileOut(BaseModel):
    id: UUID
    path: str
    file_name: str
    model_id: UUID | None
    missing_since: UtcInstant
    # Files in the folder with the same bytes that nothing else uses. One: "Use new place".
    # Several: the owner chooses, so they come first when looking for the file.
    places: list[WatchedPlaceOut]


class NewPlaceIn(BaseModel):
    place_id: UUID
