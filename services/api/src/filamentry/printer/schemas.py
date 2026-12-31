"""Request and response shapes of the printer routes. Nothing here holds an address or serial."""

from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from filamentry.activity.kept_values import NotUsed
from filamentry.alerts.contracts import PrinterSource
from filamentry.core.errors import Issue
from filamentry.core.quantities import Grams, Seconds, UtcInstant
from filamentry.core.quick_contracts import QuickResult, QuickWrite, RecordRun
from filamentry.core.signals import Provenance, Reading, SignalState
from filamentry.core.text import StorableText
from filamentry.library.contracts import FitResult
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    Capability,
    CapabilitySupport,
    ObservedChannel,
    OwnerResult,
    PauseLength,
    PrintEnd,
    PrinterStatus,
    WaitingBecause,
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
    # Instead of ``paused_until``: the server works out the end.
    length: PauseLength | None = None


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
    line_id: UUID | None = None
    spool_id: UUID | None
    channel: int | None
    grams: Grams | None
    provenance: Provenance
    after_weigh_in_g: Grams | None
    # "I don't know" what came off after the weighing during the print.
    part_after_unknown: bool = False
    weigh_in_id: UUID | None = None


class SuggestedLineView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # None: nobody knows which slot.
    channel: int | None
    spool_id: UUID | None
    estimate_g: Grams | None
    suggested_g: Grams | None
    provenance: Provenance | None
    estimate_stale: bool


class AttemptView(QuickResult):
    plan_changed_at_start: bool = Field(default_factory=bool)
    # Keep these additions optional for existing readers and their fixtures.
    issues: list[Issue] = Field(default_factory=list)
    outside_plan: bool = Field(default_factory=bool)
    id: UUID
    version: int
    printer_id: UUID | None
    origin: AttemptOrigin
    # As the printer reported it; for a print logged by hand as the owner entered it.
    state: AttemptState
    # Whether it goes on. ``not_known``: contact was lost while it printed.
    end: PrintEnd
    # How the owner says it went. None: not confirmed yet.
    owner_result: OwnerResult | None
    confirmed_at: UtcInstant | None
    # A saved result that isn't counted, and why.
    waiting_because: WaitingBecause | None
    label: str | None
    simulated: bool
    # A sample print: it gets the mark "Demo" while the marks show.
    is_demo: bool
    plate_id: UUID | None
    # The model that was printed. None: not linked, or the model is gone.
    model_id: UUID | None = None
    planned_run_id: UUID | None
    started_at: UtcInstant | None
    # Last seen printing, only for an end that nobody saw: it lies between these two moments.
    ended_after: UtcInstant | None
    # The end when it was seen (``end_seen``), otherwise the first report after it. None as well for
    # a print that was logged without an end.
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
    # Prints that may be the same one, the longest overlap first. The question about each is open.
    merge_candidates: list[UUID]
    # Hidden by the owner; it can be put back.
    removed_at: UtcInstant | None
    form_is_folded: bool
    # Only in the answer to a change: what ``POST /printer/undo`` takes to undo it.
    undo_id: UUID | None = None


class UsageLineRequest(BaseModel):
    add: bool = Field(default_factory=bool)
    line_id: UUID | None = None
    spool_id: UUID | None = None
    channel: Channel | None = None
    grams: Grams | None = None
    provenance: Provenance = Provenance.MANUAL
    # The answer about a weighing during the print: what came off after it, or "I don't know".
    after_weigh_in_g: Grams | None = None
    part_after_unknown: bool = Field(default_factory=bool)
    weigh_in_id: UUID | None = None


class ContentResultRequest(BaseModel):
    revision_id: UUID
    good: Annotated[int, Field(ge=0, le=1000)] | None = None
    failed: Annotated[int, Field(ge=0, le=1000)] | None = None
    fit: FitResult | None = None


class PhotoChoice(BaseModel):
    """A photo that was uploaded before (``POST /uploads/print-photos``), or the camera's."""

    upload_id: UUID | None = None
    use_camera_picture: bool = False


class ResultFields(QuickWrite):
    """What the result form has on every screen (D6, "Result form").

    ``lines`` None: nothing was said about the filament yet.
    """

    result: OwnerResult | None = None
    lines: Annotated[list[UsageLineRequest], Field(max_length=MAX_LINES)] | None = None
    contents: Annotated[list[ContentResultRequest], Field(max_length=MAX_CONTENTS)] | None = None
    notes: Notes | None = None
    photo: PhotoChoice | None = None


class LogAttemptRequest(ResultFields):
    """All subject fields may be left blank."""

    model_id: UUID | None = None
    outside_plan: bool = Field(default_factory=bool)

    # Without a ``result``: "started" is still printing, the others wait for confirmation.
    status: Literal["started", "finished", "failed"] | None = None
    name: Annotated[StorableText, Field(max_length=300)] | None = None
    plate_id: UUID | None = None
    revision_id: UUID | None = None
    copies: Annotated[int, Field(ge=1, le=1000)] = 1
    printer_id: UUID | None = None
    started_at: UtcInstant | None = None
    ended_at: UtcInstant | None = None
    planned_run_id: UUID | None = None
    imported: bool = False
    history_grams: Grams | None = None

    def before_quick(self) -> dict[str, Any] | None:
        """Payload a pre-0014 client could have sent, including its original defaults."""
        new_fields = {"basis", "version", "override_tokens", "model_id", "outside_plan"}
        if self.model_fields_set & new_fields or (
            "contents" in self.model_fields_set and self.contents is None
        ):
            return None
        if any(
            line.model_fields_set & {"add", "line_id", "weigh_in_id"} for line in self.lines or ()
        ):
            return None
        payload = self.model_dump(mode="json", exclude=new_fields)
        for line in payload["lines"] or ():
            line.pop("line_id")
            line.pop("weigh_in_id")
            line.pop("add")
        if payload["contents"] is None:
            payload["contents"] = []
        return payload


class RecordRunRequest(RecordRun):
    """The same optional evidence as the result form, with the run as the subject."""

    # A detailed log can repeat the subject the owner saw. The URL still decides the run.
    planned_run_id: UUID | None = None
    plate_id: UUID | None = None
    model_id: UUID | None = None
    name: Annotated[StorableText, Field(max_length=300)] | None = None
    started_at: UtcInstant | None = None
    ended_at: UtcInstant | None = None
    notes: Notes | None = None
    photo: PhotoChoice | None = None


class VersionRequest(BaseModel):
    version: int


class ChangeRequest(VersionRequest):
    """``not_used``: what the owner didn't keep when a field had changed on another device too."""

    not_used: NotUsed = []


class MatchRequest(ChangeRequest):
    plate_id: UUID | None = None
    # A valid answer: the job has no model in the library.
    not_in_library: bool = False
    planned_run_id: UUID | None = None


class ContentCopies(BaseModel):
    revision_id: UUID
    copies: Annotated[int, Field(ge=1, le=1000)]


class ContentsRequest(ChangeRequest):
    contents: Annotated[list[ContentCopies], Field(max_length=MAX_CONTENTS)]
    # The owner says that nothing else was on the plate. Without it, a plate that was only partly
    # known stays that way.
    is_everything: bool = False


class TimesRequest(BaseModel):
    """The times of a print logged by hand, both as they are now in the form. None: unknown."""

    started_at: UtcInstant | None
    ended_at: UtcInstant | None


class ConfirmRequest(ResultFields, ChangeRequest):
    name: Annotated[StorableText, Field(max_length=300)] | None = None
    version: int
    patch: bool = False
    # The same as ``result``, in the words of the printer.
    outcome: Literal["succeeded", "failed", "cancelled"] | None = None
    # ``ResultFormFacts.basis`` of the form. When it is different by now, nothing is saved.
    basis: str | None = None
    times: TimesRequest | None = None
    elapsed_s: Annotated[Seconds, Field(le=MAX_ELAPSED_S)] | None = None
    corrects: int | None = None


class MergeRequest(VersionRequest):
    other_attempt_id: UUID
    other_version: int | None = None
    # Of two results, the print whose result goes in the form. Required when both have one.
    keep_result: UUID | None = None


class OtherPrintRequest(VersionRequest):
    other_attempt_id: UUID


class FoldedRequest(BaseModel):
    is_folded: bool


class UndoRequest(BaseModel):
    undo_id: UUID


class UndoResult(BaseModel):
    """The prints that are as they were again."""

    attempt_ids: list[UUID]


class AcceptedPrint(VersionRequest):
    """One print of the list that the owner saw."""

    attempt_id: UUID
    basis: str


class AcceptEstimatesRequest(BaseModel):
    prints: Annotated[list[AcceptedPrint], Field(min_length=1, max_length=500)]


class SkippedAttempt(BaseModel):
    attempt_id: UUID
    reason: str


class AcceptEstimatesResult(BaseModel):
    accepted: list[UUID]
    skipped: list[SkippedAttempt]
    # Takes back every accepted print, or none.
    undo_id: UUID | None = None


class LoosePhotoView(BaseModel):
    id: UUID


class AttemptReference(BaseModel):
    """What a request with an idempotency key returns, also when it is repeated."""

    id: UUID
    undo_id: UUID | None = None
    plan_changed_at_start: bool = False


class DemoState(BaseModel):
    """What the strip above every page and the "Demo" marks go by."""

    demo_data_loaded: bool
    printer_source: PrinterSource
    # False: no item gets the mark, whatever its ``is_demo`` says.
    show_demo_marks: bool
