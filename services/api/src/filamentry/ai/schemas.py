"""Request and response shapes of the ai routes."""

from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from filamentry.ai.answers import MAX_DURATION_S, LibraryFilter, PlateFilter
from filamentry.ai.contracts import (
    AiState,
    Feature,
    ProposalKind,
    ProposalStatus,
    ProviderKind,
    RunStatus,
    Sensitivity,
)
from filamentry.ai.text import PlainText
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
    background_expiry_s: Annotated[int, Field(ge=60, le=MAX_DURATION_S)]
    detection_sensitivity: Sensitivity
    detection_persistence_s: Annotated[int, Field(ge=0, le=900)]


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
    question: Annotated[PlainText, Field(min_length=1, max_length=500)]
    model_id: UUID | None = None  # the model the owner is looking at


class FiltersRequest(BaseModel):
    library_filter: LibraryFilter | None = None
    plate_filter: PlateFilter | None = None


class SuggestRequest(BaseModel):
    model_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]
    features: Annotated[list[Feature], Field(min_length=1, max_length=2)] = [Feature.TAGS]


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
    # Accepted while the model had this tag already, as it is written there: nothing was added, so
    # there is nothing to undo. ``message`` is what to show for it.
    existing_tag: str | None
    message: str | None = None
    correlation_id: str
    created_at: UtcInstant
    decided_at: UtcInstant | None


class AcceptRequest(BaseModel):
    # The owner's wording when he edited a tag or a text.
    value: Annotated[PlainText, Field(min_length=1, max_length=2000)] | None = None
    # His filters when he edited a suggested search filter.
    library_filter: LibraryFilter | None = None
    plate_filter: PlateFilter | None = None

    @model_validator(mode="after")
    def one_edit_at_most(self) -> Self:
        if sum(item is not None for item in self.edits()) > 1:
            raise ValueError("Send one edited value, not several.")

        return self

    def edits(self) -> tuple[str | LibraryFilter | PlateFilter | None, ...]:
        return (self.value, self.library_filter, self.plate_filter)

    def edited(self) -> str | LibraryFilter | PlateFilter | None:
        return next((item for item in self.edits() if item is not None), None)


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
    # Accepted, but the model had the tag already: what to show, without an undo.
    message: str | None = None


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
    attempt_started_at: UtcInstant | None
    watched_from: UtcInstant | None
    watched_until: UtcInstant | None
    start_unknown: bool
    end_unknown: bool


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
    looks: int  # above 1: a stretch in which the detector did not run
    status: str
    reason: str | None
    frame_at: UtcInstant | None
    has_picture: bool
    findings: dict[str, Any]
    sample_output: bool
    simulated: bool


class TrialCreate(BaseModel):
    name: Annotated[PlainText, Field(min_length=1, max_length=100)]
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
