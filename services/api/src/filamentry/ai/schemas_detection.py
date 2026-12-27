"""Shapes of camera detection: coverage, settings, looks, and pictures of the next print."""

from datetime import date
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.ai.contracts import (
    AiState,
    DetectionKind,
    DetectionSource,
    MissReason,
    SavedPrintState,
    Sensitivity,
    TrialKind,
)
from filamentry.ai.coverage_rules import Claim, StretchKind
from filamentry.ai.schemas import FromRecord
from filamentry.core.quantities import Seconds, UtcInstant


# ── Coverage of one print ───────────────────────────────────────────────────────────────────────
class CoverageStretch(FromRecord):
    began_at: UtcInstant
    ended_at: UtcInstant
    kind: StretchKind
    reason: MissReason | None
    looks: int


class MissedLooks(BaseModel):
    reason: MissReason
    count: int


class PrintCoverageOut(BaseModel):
    """``coverage_rules.PrintCoverage``. Nobody else works out a percentage."""

    attempt_id: UUID
    stretches: list[CoverageStretch]
    checked: int
    expected: int
    percent: int | None  # None: "Not checked", or no look was due yet
    missed: list[MissedLooks]  # most frequent first
    claim: Claim
    paused_s: Seconds
    pauses: int
    counted_until: UtcInstant | None
    start_known: bool
    end_known: bool
    last_checked_at: UtcInstant | None
    nothing_seen: bool
    reached_without_alert: int
    is_demo: bool


# ── The page "Camera detection" ─────────────────────────────────────────────────────────────────
class DetectionSettingValues(BaseModel):
    sensitivity: Sensitivity
    persistence_s: Annotated[int, Field(ge=30, le=900)]
    keep_recent_s: Annotated[int, Field(ge=600, le=7200)]


class DetectionSettingsOut(DetectionSettingValues, FromRecord):
    version: int


class DetectionSettingsUpdate(DetectionSettingValues):
    version: int


class DetectionBlock(StrEnum):
    """Why detection can't be on, or doesn't check, for a source. Codes of a refusal too."""

    TRIAL_NEEDED = "trial_needed"
    AI_OFF = "ai_off"
    NOT_SET_UP = "not_set_up"
    NO_PICTURE_MODEL = "no_picture_model"
    TEST_FAILED = "test_failed"  # the model was there, but couldn't read the picture
    NO_CAMERA = "no_camera"
    NO_PRINTER = "no_printer"


class DetectionSwitchOut(BaseModel):
    source: DetectionSource
    is_on: bool
    changed_at: UtcInstant | None  # None: never touched
    blocked_by: DetectionBlock | None
    version: int


class DetectionSwitchUpdate(BaseModel):
    source: DetectionSource
    is_on: bool
    # With "Turn on with Medium" the sensitivity is saved in the same step.
    sensitivity: Sensitivity | None = None
    version: int


class PrintAlert(BaseModel):
    alert_id: UUID
    # None: the alert doesn't say which.
    problem: DetectionKind | None


class CheckedPrint(BaseModel):
    """A print with its coverage. ``coverage`` None: it was never checked."""

    attempt_id: UUID
    name: str
    started_at: UtcInstant | None
    is_demo: bool
    coverage: PrintCoverageOut | None
    alerts: list[PrintAlert]


class DetectionModel(BaseModel):
    """The model that reads the pictures of the owner's own prints."""

    name: str | None  # None: not set up
    node_name: str
    state: AiState
    not_checking_since: UtcInstant | None
    changed_since_trial: bool


class TrialNote(BaseModel):
    """What the page quotes of the trial with a result."""

    kind: TrialKind
    is_example: bool
    sensitivity: Sensitivity
    failures_found: int | None
    failures: int
    false_alarms: int | None
    fine_s: Seconds


class KeptPictures(BaseModel):
    count: int
    size_bytes: int | None  # None: there are none to go by


class DetectionPage(BaseModel):
    source: DetectionSource | None  # None: no printer
    settings: DetectionSettingsOut
    switches: list[DetectionSwitchOut]
    this_print: CheckedPrint | None
    earlier_prints: list[CheckedPrint]
    model: DetectionModel
    trial: TrialNote | None
    recent_pictures: KeptPictures
    # The sizes offered for "Keep recent pictures", by seconds. Empty when nothing is known.
    expected_sizes: dict[int, int]


class DetectionTry(BaseModel):
    """What "Try again" gave. It adds no expected picture.

    Neither checked nor a ``reason``: the print is paused or not printing yet, so nothing is due.
    """

    was_checked: bool
    reason: MissReason | None


# ── "Save pictures of my next print" ────────────────────────────────────────────────────────────
class SaveBlock(StrEnum):
    DEMO_PICTURES = "demo_pictures"
    NO_PRINTER = "no_printer"
    NO_CAMERA = "no_camera"
    DISK_FULL = "disk_full"


class SavePrintRequest(BaseModel):
    max_bytes: Annotated[int, Field(ge=10_000_000, le=2_000_000_000)] = 100_000_000
    # A local day, today up to 90 days ahead.
    last_day: date


class SavedPrintOut(BaseModel):
    id: UUID
    state: SavedPrintState
    attempt_id: UUID | None
    name: str | None  # of the print; None while it waits
    max_bytes: int
    last_day: date
    started_at: UtcInstant | None
    ended_at: UtcInstant | None
    pictures: int
    size_bytes: int
    in_trial: int


class SavedPrints(BaseModel):
    blocked_by: SaveBlock | None
    items: list[SavedPrintOut]


class DeletedPictures(BaseModel):
    deleted: int


# ── The older routes, until the page above takes over ───────────────────────────────────────────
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
