"""Request and response shapes of the ai routes."""

from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from filamentry.ai.answers import LibraryFilter, PlateFilter
from filamentry.ai.contracts import (
    AiState,
    Feature,
    ProposalKind,
    ProposalStatus,
    ProviderKind,
    RunStatus,
    Sensitivity,
)
from filamentry.core.quantities import UtcInstant


class FromRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ControlValues(BaseModel):
    enabled: bool
    ask_enabled: bool
    tags_enabled: bool
    summaries_enabled: bool
    detection_enabled: bool
    auto_generate: bool
    auto_accept_tags: bool
    queue_limit: Annotated[int, Field(ge=1, le=1000)]
    # One model call must end before the job's 5-minute lease does.
    run_timeout_s: Annotated[int, Field(ge=5, le=240)]
    background_expiry_s: Annotated[int, Field(ge=60)]
    detection_sensitivity: Sensitivity
    detection_persistence_s: Annotated[int, Field(ge=0, le=900)]
    detection_interval_s: Annotated[int, Field(ge=5, le=600)]


class ControlsOut(ControlValues, FromRecord):
    version: int


class ControlsUpdate(ControlValues):
    version: int


class RunOut(FromRecord):
    id: UUID
    feature: Feature
    status: RunStatus
    provider_kind: ProviderKind
    model_name: str | None
    sample: bool
    model_id: UUID | None
    inputs: dict[str, Any]
    error_code: str | None
    error: str | None
    retry_of: UUID | None
    correlation_id: str
    created_at: UtcInstant
    started_at: UtcInstant | None
    finished_at: UtcInstant | None


class StatusOut(FromRecord):
    name: str
    provider_kind: ProviderKind
    text_model: str | None
    vision_model: str | None
    sample: bool
    state: AiState
    detail: str | None
    checked_at: UtcInstant | None
    capabilities: dict[str, Any] | None
    queued: dict[str, int]  # waiting or running, per lane
    last_run: RunOut | None
    last_error: RunOut | None


class AskRequest(BaseModel):
    question: Annotated[str, Field(min_length=1, max_length=500)]
    model_id: UUID | None = None  # the model the owner is looking at


class FiltersRequest(BaseModel):
    library_filter: LibraryFilter | None = None
    plate_filter: PlateFilter | None = None


class SuggestRequest(BaseModel):
    model_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]
    features: Annotated[list[Feature], Field(min_length=1)] = [Feature.TAGS]


class RunList(BaseModel):
    runs: list[RunOut]


class ProposalOut(FromRecord):
    id: UUID
    run_id: UUID
    kind: ProposalKind
    model_id: UUID | None
    model_name: str | None
    value: dict[str, Any]
    based_on: dict[str, Any]
    evidence: dict[str, Any]
    provider_kind: ProviderKind
    model_version: str | None
    sample: bool
    status: ProposalStatus
    automatic: bool
    accepted_value: dict[str, Any] | None
    correlation_id: str
    created_at: UtcInstant
    decided_at: UtcInstant | None


class AcceptRequest(BaseModel):
    # The owner's wording when he edited the suggestion.
    value: Annotated[str, Field(min_length=1, max_length=2000)] | None = None


class Decision(AcceptRequest):
    proposal_id: UUID
    accept: bool


class DecisionsRequest(BaseModel):
    decisions: Annotated[list[Decision], Field(min_length=1, max_length=200)]


class DecisionResult(BaseModel):
    proposal_id: UUID
    status: ProposalStatus | None
    error_code: str | None = None
    error: str | None = None


class DecisionResults(BaseModel):
    results: list[DecisionResult]


class SummaryOut(BaseModel):
    """The accepted summary. None values: there is none yet."""

    model_id: UUID
    text: str | None
    proposal_id: UUID | None
    edited: bool
    sample: bool
    model_version: str | None


class CoverageOut(FromRecord):
    attempt_id: UUID
    # Only known here while the print runs.
    printer_id: UUID | None = None
    label: str | None = None
    verdict: str  # "not_checked", "nothing_seen" or "possible_issue"
    checked: int
    expected: int
    missed_reasons: dict[str, int]
    last_usable_frame_at: UtcInstant | None
    possible_issues: list[str]


class DetectionOut(BaseModel):
    enabled: bool
    model_state: AiState
    sample: bool
    attempts: list[CoverageOut]


class SampleOut(FromRecord):
    id: UUID
    attempt_id: UUID
    printer_id: UUID
    sampled_at: UtcInstant
    status: str
    reason: str | None
    frame_at: UtcInstant | None
    has_picture: bool
    findings: dict[str, Any]
    sample_output: bool
    simulated: bool


class TrialCreate(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    interval_s: Annotated[int, Field(ge=1, le=600)] = 30
    sensitivity: Sensitivity = Sensitivity.NORMAL
    persistence_s: Annotated[int, Field(ge=0, le=900)] = 30


class TrialOut(FromRecord):
    id: UUID
    name: str
    status: str
    interval_s: int
    sensitivity: Sensitivity
    persistence_s: int
    provider_kind: ProviderKind | None
    model_version: str | None
    result: dict[str, Any] | None
    created_at: UtcInstant
    frame_count: int = 0
