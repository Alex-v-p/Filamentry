"""Shapes of the switches, the node and the runs. The other parts have their own ``schemas_*``."""

from enum import StrEnum
from typing import Annotated, Any, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidatorFunctionWrapHandler, field_validator

from filamentry.ai.answers import MAX_DURATION_S
from filamentry.ai.contracts import (
    AiState,
    Feature,
    ProviderKind,
    RunItemState,
    RunStarter,
    RunStatus,
    Sensitivity,
)
from filamentry.core.quantities import Seconds, UtcInstant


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


class RunList(BaseModel):
    runs: list[RunOut]


# ── AI settings: the switches and limits, without camera detection ──────────────────────────────
class AiSettingValues(BaseModel):
    ai_on: bool
    answers_on: bool
    tags_on: bool
    descriptions_on: bool
    meaning_on: bool
    sample_ai_on: bool
    tags_for_new_models: bool
    accept_ai_tags: bool
    queue_limit: Annotated[int, Field(ge=1, le=1000)]
    run_timeout_s: Annotated[int, Field(ge=5, le=240)]
    background_expiry_s: Annotated[int, Field(ge=3600, le=168 * 3600)]

    @field_validator("background_expiry_s", mode="wrap")
    @classmethod
    def legacy_drop_time(cls, value: object, check: ValidatorFunctionWrapHandler) -> int:
        # The schema names the limit for a new value. The settings route also accepts an
        # unchanged value saved under the former limit.
        if isinstance(value, int) and 60 <= value < 3600:
            return value

        return cast(int, check(value))


class AiSettingsUpdate(AiSettingValues):
    version: int


class AiPart(StrEnum):
    """What can be on or off, and can work or not."""

    ANSWERS = "answers"
    TAGS = "tags"
    DESCRIPTIONS = "descriptions"
    MEANING = "meaning"
    DETECTION = "detection"


class AiBlock(StrEnum):
    """Why a part can't work now, whatever its switch says."""

    AI_OFF = "ai_off"
    NOT_SET_UP = "not_set_up"
    NO_ANSWER = "no_answer"
    NOT_ALLOWED = "not_allowed"  # the address isn't in the own network
    TEST_FAILED = "test_failed"  # its step of the last connection test
    NO_PICTURE_MODEL = "no_picture_model"
    SAMPLE_ONLY = "sample_only"


class AiPartState(BaseModel):
    part: AiPart
    is_on: bool
    blocked_by: AiBlock | None


class ConnectionStep(StrEnum):
    ADDRESS = "address"
    TEXT = "text"
    PICTURES = "pictures"
    MEANING = "meaning"


class StepOutcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    NOT_SET_UP = "not_set_up"
    NOT_RUN = "not_run"  # a step before it failed, or the time was over


class StepResult(BaseModel):
    step: ConnectionStep
    outcome: StepOutcome
    reason: str | None  # an error code
    took_s: Seconds | None


class ConnectionTest(BaseModel):
    """Four steps, always in this order."""

    steps: list[StepResult]
    tested_at: UtcInstant


class AiNode(BaseModel):
    """Never its address. Names of models are None when they aren't set up."""

    name: str
    state: AiState
    state_since: UtcInstant | None
    checked_at: UtcInstant | None
    text_model: str | None
    picture_model: str | None
    embedding_model: str | None
    test: ConnectionTest | None


class AiSettingsPage(AiSettingValues):
    version: int
    parts: list[AiPartState]
    node: AiNode
    # Only with demo data and without a real node.
    has_sample_ai: bool
    # The stored switch. Older saved responses may only carry the effective ai_on.
    ai_saved_on: bool | None = None


class AiSettingsSaved(BaseModel):
    settings: AiSettingsPage
    cancelled_runs: int
    # Those same runs, for ``/runs/put-back``: "Undo" puts back exactly these.
    cancelled_run_ids: list[UUID]
    # The entry in Activity that "Undo" takes back; None when nothing changed.
    event_id: UUID | None


# ── Latest runs and one run ─────────────────────────────────────────────────────────────────────
class RunSort(StrEnum):
    QUESTION = "question"
    TAGS = "tags"
    DESCRIPTION = "description"
    CAMERA_CHECKS = "camera_checks"  # one row per print
    TRIAL = "trial"
    MEANING = "meaning"  # comparing models, not a search


class RunButton(StrEnum):
    CANCEL = "cancel"
    TRY_AGAIN = "try_again"
    CONTINUE = "continue"
    DETAILS = "details"


class RunSubject(BaseModel):
    """The model or print it is about, with its present name."""

    kind: str
    id: UUID
    name: str
    is_demo: bool


class RunRow(BaseModel):
    # None for the camera checks of a print, which are no run.
    id: UUID | None
    sort: RunSort
    status: RunStatus
    subject: RunSubject | None
    asked_at: UtcInstant
    started_at: UtcInstant | None
    finished_at: UtcInstant | None
    # Its place among those that wait, from 1. None: it doesn't wait.
    place: int | None
    done: int | None
    total: int | None
    stop_reason: str | None
    button: RunButton
    # Why the button is off, such as "ai_off".
    button_off: AiBlock | None
    sample: bool


class LatestRuns(BaseModel):
    """In the order of D8, "Latest runs"."""

    running: list[RunRow]
    waiting: list[RunRow]
    waiting_total: int
    stopped_by_ai_off: list[RunRow]
    recent: list[RunRow]


class UsedThings(BaseModel):
    """What a run used, as things and numbers: "2 revisions". Never a question or a note."""

    kind: str
    count: int


class RunItemOut(BaseModel):
    model_id: UUID
    name: str | None  # None: the model is gone
    state: RunItemState
    reason: str | None


class RunResultLink(StrEnum):
    ANSWER = "answer"
    FILTERS = "filters"
    CHANGE = "change"
    TAGS = "tags"
    DESCRIPTION = "description"


class RunDetails(RunRow):
    model_name: str | None
    started_by: RunStarter | None
    drops_at: UtcInstant | None
    took_s: Seconds | None
    used: list[UsedThings]
    items: list[RunItemOut]
    # A code for "What came of it", such as "accepted" or "not_decided".
    came_of_it: str | None
    result: RunResultLink | None
    first_try_id: UUID | None


class RunsPutBackRequest(BaseModel):
    # Turning AI off can cancel two full queues: 1,000 questions and 1,000 other runs.
    run_ids: Annotated[list[UUID], Field(min_length=1, max_length=3000)]


class RunsPutBack(BaseModel):
    put_back: int
