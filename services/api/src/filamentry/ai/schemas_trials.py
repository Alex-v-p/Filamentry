"""Shapes of the trial: pictures, labels, runs and what detection got wrong."""

from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.ai.contracts import (
    DetectionKind,
    MissReason,
    ProviderKind,
    Sensitivity,
    TrialKind,
    TrialLabel,
    TrialRunState,
)
from filamentry.ai.pictures import PictureOrigin
from filamentry.ai.schemas import FromRecord
from filamentry.ai.text import PlainText
from filamentry.core.pagination import Page
from filamentry.core.quantities import Seconds, UtcInstant


# ── The trial page ──────────────────────────────────────────────────────────────────────────────
class TrialBlock(StrEnum):
    """Why a button of the trial is off. Codes of a refusal too."""

    AI_OFF = "ai_off"
    NOT_SET_UP = "not_set_up"
    NO_ANSWER = "no_answer"
    NO_PICTURE_MODEL = "no_picture_model"
    SAMPLE_AI = "sample_ai"  # can't check own pictures
    TOO_FEW_LABELS = "too_few_labels"
    TOO_FEW_FAILURES = "too_few_failures"
    TRIAL_RUNS = "trial_runs"
    EXAMPLE_ONLY = "example_only"  # doesn't count for an own printer
    IN_USE = "in_use"  # the sensitivity that is on now
    NO_PRINTER = "no_printer"
    NO_CAMERA = "no_camera"


class KindFound(BaseModel):
    kind: DetectionKind
    failures: int
    found: int


class SensitivityFigures(BaseModel):
    """``trial_figures.TrialFigures`` for one sensitivity. None: nothing to measure, never 0."""

    sensitivity: Sensitivity
    problem_pictures: int
    not_recognised: int | None
    failures: int
    failures_found: int | None
    failures_not_checked: int
    by_kind: list[KindFound]
    usual_delay_s: Seconds | None
    false_alarms: int | None
    fine_s: Seconds
    false_alarms_per_hour: float | None
    turn_on_blocked_by: TrialBlock | None


class TrialCounts(BaseModel):
    """Every group apart; none is ever added to the good ones."""

    pictures: int
    labelled: int
    not_labelled: int
    skipped: int
    left_out: int
    without_time: int
    single_problem_pictures: int
    failures: int  # with 2 pictures or more, for the minimum of a run
    # Added after the result, or labelled only since: they aren't in its figures.
    added_since_result: int


class TrialRunOut(FromRecord):
    id: UUID
    state: TrialRunState
    model_version: str | None
    sample: bool
    done: int
    total: int
    stop_reason: MissReason | None
    started_at: UtcInstant | None
    finished_at: UtcInstant | None
    # What is left at the usual speed of this model. None: no history.
    left_s: Seconds | None


class MissedPictures(BaseModel):
    reason: MissReason
    count: int


class TrialResultOut(BaseModel):
    run: TrialRunOut
    checked: int
    not_checked: int
    not_checked_reasons: list[MissedPictures]
    # Low, Medium and High, counted now from the kept scores and the present labels.
    figures: list[SensitivityFigures]
    persistence_s: Seconds
    model_changed_since: bool


class TrialState(StrEnum):
    PREPARING = "preparing"
    RUNNING = "running"
    STOPPED = "stopped"
    RESULT = "result"


class TrialView(BaseModel):
    id: UUID
    kind: TrialKind
    is_example: bool
    state: TrialState
    counts: TrialCounts
    # The usual time between two pictures. None: they don't say.
    usual_gap_s: Seconds | None
    # The run that goes on or stopped, also beside an older result.
    current_run: TrialRunOut | None
    result: TrialResultOut | None
    expected_run_s: Seconds | None
    run_blocked_by: TrialBlock | None
    change_blocked_by: TrialBlock | None


class TrialPage(BaseModel):
    """Both None: there is no trial, so the page is the start of one."""

    with_result: TrialView | None
    new: TrialView | None
    sample_pictures: int
    # Prints whose saved pictures can be used in a trial.
    has_saved_pictures: bool


class NewTrialRequest(BaseModel):
    kind: TrialKind


# ── Adding pictures ─────────────────────────────────────────────────────────────────────────────
class SkipReason(StrEnum):
    DEMO_PICTURE = "demo_picture"
    NOT_A_PICTURE = "not_a_picture"
    TOO_LARGE = "too_large"
    TOO_MANY = "too_many"
    SAME_SECOND = "same_second"
    NO_LONGER_KEPT = "no_longer_kept"


class AddOutcome(StrEnum):
    ADDED = "added"
    ALREADY_THERE = "already_there"
    SKIPPED = "skipped"


class UploadedPicture(BaseModel):
    outcome: AddOutcome
    reason: SkipReason | None
    picture_id: UUID | None


class SkippedPictures(BaseModel):
    reason: SkipReason
    count: int


class AddedPictures(BaseModel):
    added: int
    already_there: int
    skipped: list[SkippedPictures]
    # For "Undo": exactly the ones that this request added.
    picture_ids: list[UUID]


class FromAlertRequest(BaseModel):
    alert_id: UUID


class FromSavedPrintRequest(BaseModel):
    saved_print_id: UUID


# ── Labelling ───────────────────────────────────────────────────────────────────────────────────
class PictureView(StrEnum):
    ALL = "all"
    NOT_LABELLED = "not_labelled"
    SKIPPED = "skipped"
    LEFT_OUT = "left_out"


class TrialPictureOut(FromRecord):
    id: UUID
    position: int
    taken_at: UtcInstant | None
    file_name: str | None
    origin: PictureOrigin
    label: TrialLabel | None
    skipped: bool
    left_out: bool


class PictureIds(BaseModel):
    """Exactly these pictures, all of this trial; others are refused."""

    picture_ids: Annotated[list[UUID], Field(min_length=1, max_length=5000)]


class LabelsRequest(PictureIds):
    # None with ``skipped`` false: no label again.
    label: TrialLabel | None
    skipped: bool = False


class ChangedPictures(BaseModel):
    changed: int
    # For "Undo": exactly the ones that changed.
    picture_ids: list[UUID]


# ── What it got wrong ───────────────────────────────────────────────────────────────────────────
class MistakeSort(StrEnum):
    MISSED = "missed"
    FALSE_ALARM = "false_alarm"


class DetectionSaid(StrEnum):
    OTHER_PROBLEM = "other_problem"
    TOO_SHORT = "too_short"
    NOTHING_CHECKED = "nothing_checked"
    PARTLY_CHECKED = "partly_checked"
    NOTHING_WRONG = "nothing_wrong"


class TrialMistake(BaseModel):
    sort: MistakeSort
    # What was missed, or what the alarm was for.
    kind: DetectionKind
    labels: list[TrialLabel]
    pictures: list[TrialPictureOut]
    not_checked: int
    not_checked_reason: MissReason | None
    # Only for a missed failure.
    said: DetectionSaid | None
    said_kind: DetectionKind | None
    said_in: int | None
    # Exists for sample pictures only, as a code.
    explanation: str | None


class TrialMistakes(Page[TrialMistake]):
    sensitivity: Sensitivity
    missed: int
    false_alarms: int


# ── The older routes, until the ones above take over ────────────────────────────────────────────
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
