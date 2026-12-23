"""Request and response shapes of the imports routes."""

from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.core.signals import Provenance
from filamentry.imports.contracts import ImportStatus, PlateReadiness
from filamentry.imports.decisions import RevisionAction
from filamentry.imports.filing import QuestionKind
from filamentry.imports.watched import FolderState

Name = Annotated[str, Field(min_length=1, max_length=200)]
Copies = Annotated[int, Field(ge=1, le=10_000)]


class FromAttributes(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ParseProblemOut(FromAttributes):
    code: str
    message: str


class FoundOut(BaseModel):
    """What the file held. Unknown figures are counted, never added as zero."""

    kind: str
    plates: int
    known_grams: Grams
    plates_without_grams: int
    known_duration_s: Seconds
    plates_without_duration: int
    problems: list[ParseProblemOut]
    metadata: dict[str, str]


class ProjectCandidateOut(FromAttributes):
    project_id: UUID
    model_id: UUID
    display_name: str
    score: float
    reasons: list[str]


class PartProposalOut(BaseModel):
    name: str
    quantity: int
    optional: bool
    object_names: list[str]
    existing_part_id: UUID | None


class QuestionOut(BaseModel):
    """What the owner has to decide. Which fields are filled depends on ``kind``."""

    kind: QuestionKind
    model_id: UUID | None = None
    project_id: UUID | None = None
    candidates: list[ProjectCandidateOut] = []
    part_ids: list[UUID] = []
    parts: list[PartProposalOut] = []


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
    """A project, or an existing model; with neither, a new model."""

    project_id: UUID | None = None
    model_id: UUID | None = None
    new_model_name: Name | None = None


class RevisionAnswerIn(VersionedAnswer):
    action: RevisionAction
    part_ids: list[UUID] = []
    part_name: Name | None = None


class PartChoiceIn(BaseModel):
    name: Name
    quantity: Copies = 1
    optional: bool = False
    object_names: list[str]
    existing_part_id: UUID | None = None


class PartsAnswerIn(VersionedAnswer):
    one_part: bool = False
    parts: list[PartChoiceIn] = []


class ChannelIn(BaseModel):
    channel: Annotated[int, Field(ge=1, le=64)]
    material: str | None = None
    colour_name: str | None = None
    colour_hex: Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")] | None = None
    grams: Grams | None = None


class ChannelOut(FromAttributes):
    channel: int
    material: str | None
    colour_name: str | None
    colour_hex: str | None
    grams: Grams | None


class PlateContentModel(FromAttributes):
    revision_id: UUID
    copies: Copies


class EstimateIn(BaseModel):
    channels: list[ChannelIn] = []
    total_grams: Grams | None = None
    duration_s: Annotated[int, Field(gt=0)] | None = None


class PlateIn(EstimateIn):
    model_id: UUID
    name: Name
    contents: list[PlateContentModel] = []
    slicer_plate_id: Annotated[str, Field(max_length=20)] | None = None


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
    conflicts: list[str]


class TotalsOut(FromAttributes):
    known_grams: Grams
    plates_without_grams: int
    known_duration_s: Seconds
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
    conflicts: list[str]
    accepted: bool
    current: bool
    replaced: bool
    stale_reason: str | None
    created_at: UtcInstant


class GroupModel(FromAttributes):
    name: Name
    paths: Annotated[list[str], Field(min_length=1)]


class PreviewOut(BaseModel):
    groups: list[GroupModel]


class AcceptPreviewIn(BaseModel):
    # None accepts the proposal as it is.
    groups: list[GroupModel] | None = None


class AcceptPreviewOut(BaseModel):
    accepted_files: int


class WatchedOut(BaseModel):
    state: FolderState
    last_scan_at: UtcInstant | None
    last_successful_scan_at: UtcInstant | None
    preview_accepted_at: UtcInstant | None
    proposed_files: int
    missing_files: list[str]
    duplicate_files: list[str]
    skipped: list[str]
