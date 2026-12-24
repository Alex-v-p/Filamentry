"""Request and response shapes of the printer routes. Nothing here holds an address or serial."""

from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from filamentry.alerts.contracts import PrinterSource
from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.core.signals import Provenance, Reading, SignalState
from filamentry.core.text import StorableText
from filamentry.library.contracts import FitResult
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    Capability,
    CapabilitySupport,
    ObservedChannel,
    PrinterStatus,
)

Notes = Annotated[StorableText, Field(max_length=4000)]

# Far longer than any print, and well inside the database's integer.
MAX_ELAPSED_S = 30 * 24 * 60 * 60

# A plate has a handful of parts and a printer a handful of channels.
MAX_CONTENTS = 200
MAX_LINES = 64

Channel = Annotated[int, Field(ge=0, le=255)]


class CameraView(BaseModel):
    state: SignalState
    received_at: UtcInstant | None
    age_s: int | None
    # The same picture for too long: never show it as live.
    frozen: bool
    # False: the frame route has nothing to give.
    has_frame: bool


class LastKnown(BaseModel):
    """What was true when the printer last said something."""

    status: PrinterStatus
    job_label: str | None
    observed_at: UtcInstant
    age_s: int


class ConnectionView(BaseModel):
    last_contact_at: UtcInstant | None
    last_success_at: UtcInstant | None
    last_error: str | None
    last_error_at: UtcInstant | None
    reconnect_count: int
    diagnostics: list[str]


class PrinterView(BaseModel):
    id: UUID
    display_name: str
    provider: str
    simulated: bool
    # The recording's printer: it gets the mark "Demo" while the marks show.
    is_demo: bool
    verified_hardware: bool
    configured: bool
    monitoring_paused: bool
    # "Now" on the printer's clock. Ages are counted from it.
    now: UtcInstant
    capabilities: dict[Capability, CapabilitySupport]
    status: Reading[PrinterStatus]
    job_label: str | None
    progress_pct: Reading[float]
    remaining_s: Reading[int]
    # The printer's own estimate, not the slicer's.
    printer_eta_at: UtcInstant | None
    nozzle_c: Reading[float]
    bed_c: Reading[float]
    channels: Reading[list[ObservedChannel]]
    camera: CameraView
    last_known: LastKnown | None
    connection: ConnectionView
    active_attempt_id: UUID | None


class ObservationView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    observed_at: UtcInstant
    status: str | None
    progress_pct: float | None
    remaining_s: int | None
    nozzle_c: float | None
    bed_c: float | None


class MonitoringRequest(BaseModel):
    paused: bool
    # Watching goes on by itself at this moment. None: when the owner turns it on.
    paused_until: UtcInstant | None = None


class HeaderState(StrEnum):
    """What the printer does now. ``unrecognised``: it sent a code that Filamentry doesn't know."""

    IDLE = "idle"
    PREPARING = "preparing"
    PRINTING = "printing"
    PAUSED = "paused"
    UNRECOGNISED = "unrecognised"


class HeaderResult(StrEnum):
    FINISHED = "finished"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class HeaderLastPrint(BaseModel):
    result: HeaderResult
    name: str | None
    # False: it ended while there was no contact, somewhere between the next two.
    end_seen: bool
    # The last status that was still printing, and the first one after it.
    last_printing_at: UtcInstant | None
    first_after_at: UtcInstant | None
    # A failure stays on screen until its alert is handled.
    alert_handled: bool


class HeaderStatus(BaseModel):
    """Facts for the printer status in the header (D1, "Header parts"). The page makes the words."""

    printer_id: UUID | None  # None: set up, but never looked at yet
    is_demo: bool
    # "Now" on the printer's clock; the times below are on that clock too.
    now: UtcInstant
    watching_paused: bool
    watching_paused_until: UtcInstant | None  # on the real clock; None: until it is turned on
    # The last status that came from the printer. None: nothing was received yet.
    last_status_at: UtcInstant | None
    # Too old to say what the printer does now.
    is_outdated: bool
    has_free_connection: bool
    state: HeaderState
    progress_pct: float | None
    finish_at: UtcInstant | None
    print_name: str | None
    last_print: HeaderLastPrint | None


class ContentView(BaseModel):
    revision_id: UUID
    model_name: str | None
    part_name: str | None
    revision_label: str | None
    copies: int
    good: int | None
    failed: int | None
    fit: FitResult | None
    # Pre-filled answers for the completion form; not stored.
    proposed_good: int | None
    proposed_failed: int | None


class MatchView(BaseModel):
    plate_id: UUID | None
    method: str
    confirmed_by: str
    evidence: dict[str, Any]


class UsageLineView(BaseModel):
    spool_id: UUID | None
    channel: int | None
    grams: Grams | None
    provenance: Provenance
    after_weigh_in_g: Grams | None


class SuggestedLineView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    channel: int
    spool_id: UUID | None
    estimate_g: Grams | None
    suggested_g: Grams | None
    provenance: Provenance | None
    estimate_stale: bool


class AttemptView(BaseModel):
    id: UUID
    version: int
    printer_id: UUID | None
    origin: AttemptOrigin
    state: AttemptState
    label: str | None
    simulated: bool
    # A sample print: it gets the mark "Demo" while the marks show.
    is_demo: bool
    plate_id: UUID | None
    planned_run_id: UUID | None
    started_at: UtcInstant | None
    # Last seen printing, only for an end that nobody saw: it lies between these two moments.
    ended_after: UtcInstant | None
    # The end when it was seen (``end_seen``), otherwise the first report after it.
    ended_by: UtcInstant | None
    end_seen: bool
    elapsed_s: Seconds | None
    # First seen part way: the times and elapsed are a minimum.
    joined_late: bool
    possible_duplicate: bool
    notes: str | None
    has_photo: bool
    match: MatchView | None
    contents: list[ContentView]
    # False: ``contents`` lists only what is known, possibly nothing. Never show that as 0.
    contents_known: bool
    usage_confirmed: bool
    settlement_complete: bool
    settlement_number: int | None
    usage_lines: list[UsageLineView]
    history_grams: Grams | None
    suggested_lines: list[SuggestedLineView]
    merge_candidates: list[UUID]


class MatchCandidateView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    plate_id: UUID
    plate_name: str | None
    score: float
    exact: bool
    reasons: list[str]


class LogAttemptRequest(BaseModel):
    status: Literal["started", "finished", "failed"]
    name: Annotated[StorableText, Field(max_length=300)] | None = None
    plate_id: UUID | None = None
    printer_id: UUID | None = None
    started_at: UtcInstant | None = None
    ended_at: UtcInstant | None = None
    planned_run_id: UUID | None = None
    notes: Notes | None = None
    imported: bool = False
    history_grams: Grams | None = None


class VersionRequest(BaseModel):
    version: int


class MatchRequest(VersionRequest):
    plate_id: UUID | None = None
    # A valid answer: the job has no model in the library.
    not_in_library: bool = False
    planned_run_id: UUID | None = None


class ContentCopies(BaseModel):
    revision_id: UUID
    copies: Annotated[int, Field(ge=1, le=1000)]


class ContentsRequest(VersionRequest):
    contents: Annotated[list[ContentCopies], Field(max_length=MAX_CONTENTS)]
    # The owner says that nothing else was on the plate. Without it, a plate that was only partly
    # known stays that way.
    is_everything: bool = False


class UsageLineRequest(BaseModel):
    spool_id: UUID | None = None
    channel: Channel | None = None
    grams: Grams | None = None
    provenance: Provenance = Provenance.MANUAL
    after_weigh_in_g: Grams | None = None


class ContentResultRequest(BaseModel):
    revision_id: UUID
    good: Annotated[int, Field(ge=0, le=1000)] | None = None
    failed: Annotated[int, Field(ge=0, le=1000)] | None = None
    fit: FitResult | None = None


class ConfirmRequest(VersionRequest):
    outcome: AttemptState | None = None
    lines: Annotated[list[UsageLineRequest], Field(max_length=MAX_LINES)] | None = None
    contents: Annotated[list[ContentResultRequest], Field(max_length=MAX_CONTENTS)] = []
    notes: Notes | None = None
    elapsed_s: Annotated[Seconds, Field(le=MAX_ELAPSED_S)] | None = None
    corrects: int | None = None


class MergeRequest(VersionRequest):
    other_attempt_id: UUID


class SkippedAttempt(BaseModel):
    attempt_id: UUID
    reason: str


class AcceptEstimatesResult(BaseModel):
    accepted: list[UUID]
    skipped: list[SkippedAttempt]


class AttemptReference(BaseModel):
    """What a request with an idempotency key returns, also when it is repeated."""

    id: UUID


class DemoState(BaseModel):
    """What the strip above every page and the "Demo" marks go by."""

    demo_data_loaded: bool
    printer_source: PrinterSource
    # False: no item gets the mark, whatever its ``is_demo`` says.
    show_demo_marks: bool
