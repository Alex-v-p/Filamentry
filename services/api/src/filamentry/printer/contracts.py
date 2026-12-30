"""The read-only observer interface and what other modules may know about printers.

There is deliberately no method, field or enum here that changes a printer. Adding one is out of
bounds (``docs/handover/OWNER.md``), for the owner's routes, jobs, AI tools and providers alike.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from filamentry.activity.contracts import LinkedItem
from filamentry.alerts.contracts import CameraProblem
from filamentry.core.quantities import Seconds, UtcInstant
from filamentry.core.signals import Reading, SignalState
from filamentry.printer.own_slots import slots_id
from filamentry.spools.administration import ReadingResult


class Capability(StrEnum):
    TELEMETRY = "telemetry"
    TEMPERATURES = "temperatures"
    PROGRESS = "progress"
    ETA = "eta"
    CHANNELS = "channels"
    CAMERA = "camera"
    JOB_TRANSITIONS = "job_transitions"
    DEVICE_ALERTS = "device_alerts"


class CapabilitySupport(StrEnum):
    SUPPORTED = "supported"
    UNVERIFIED = "unverified"
    TEMPORARILY_MISSING = "temporarily_missing"
    UNSUPPORTED = "unsupported"


class PrinterStatus(StrEnum):
    IDLE = "idle"
    PREPARING = "preparing"
    PRINTING = "printing"
    PAUSED = "paused"
    FINISHED = "finished"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class AttemptOrigin(StrEnum):
    OBSERVED = "observed"
    MANUAL = "manual"  # logged by the owner
    IMPORTED = "imported"  # history from before the app; never touches a spool


class AttemptState(StrEnum):
    """One real try. ``ended_unknown``: it ended in a gap, and nobody has said how."""

    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    ENDED_UNKNOWN = "ended_unknown"


class OwnerResult(StrEnum):
    """How the owner says a print went. ``unknown`` is "Don't know yet": nothing counts then."""

    GOOD = "good"
    PARTLY_GOOD = "partly_good"
    FAILED = "failed"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class StartKnown(StrEnum):
    """How the start of an observed print is known."""

    SEEN = "seen"
    RANGE = "range"  # between two moments
    FIRST_REPORT = "first_report"  # the first report said 0 %
    ALREADY_PRINTING = "already_printing"


class StretchKind(StrEnum):
    STATUS_GAP = "status_gap"
    CAMERA_GAP = "camera_gap"
    PAUSED = "paused"  # at the printer
    # Filamentry didn't look: the owner paused the monitoring, or the app wasn't running.
    NOT_WATCHED = "not_watched"
    READING_CHANGE = "reading_change"
    ERROR_CODE = "error_code"


class PauseLength(StrEnum):
    """How long Filamentry doesn't look. The printer itself goes on."""

    HOUR = "hour"
    MORNING = "morning"  # tomorrow at 07:00
    UNTIL_ON = "until_on"


class ConnectionProblem(StrEnum):
    """Why the printer or its camera gives nothing usable."""

    NO_ANSWER = "no_answer"
    REFUSED = "refused"
    NO_FREE_CONNECTION = "no_free_connection"
    # The status came in a form that the app can't read.
    UNREADABLE_STATUS = "unreadable_status"
    DAMAGED_PICTURES = "damaged_pictures"
    SAME_PICTURE = "same_picture"


class WaitingBecause(StrEnum):
    """Why a result that the owner saved isn't counted."""

    SAME_PRINT = "same_print"  # it may be the same print as one that is counted
    MERGED = "merged"  # a merge never confirms: it stands in the form until it is saved
    # Something came up since it was saved that the form would have asked about.
    CHANGED = "changed"


class ProviderDescription(BaseModel):
    model_config = ConfigDict(frozen=True)

    provider: str
    display_name: str
    verified_hardware: bool
    simulated: bool
    # Its observations carry the times of a recording, which stands still between two steps.
    has_recording_clock: bool = False
    capabilities: dict[Capability, CapabilitySupport]


class ObservedJob(BaseModel):
    """A job as the printer names it. ``external_id`` is None when the printer has no stable ID."""

    model_config = ConfigDict(frozen=True)

    external_id: str | None
    label: str | None
    channels: tuple[int, ...] = ()
    nominal_duration_s: Seconds | None = None
    # Hash of the printed payload, when the printer reports one. Only this can match exactly.
    payload_sha256: str | None = None


class ObservedChannel(BaseModel):
    """A channel report. It never proves which physical spool is loaded or what it weighs."""

    model_config = ConfigDict(frozen=True)

    channel: int
    condition: str
    label: str | None = None
    colour_name: str | None = None
    active: bool = False


class PrinterObservation(BaseModel):
    """One look at a printer. Repeating the same ``observation_key`` has no effect."""

    model_config = ConfigDict(frozen=True)

    observation_key: str
    # When this server received it; this decides the age. The replay uses its recording's clock.
    observed_at: UtcInstant
    # The printer's own clock is information only: it can be wrong.
    device_time: UtcInstant | None = None
    status: Reading[PrinterStatus]
    # The printer's own state code, kept for diagnosis. An unknown code is never read as idle.
    raw_status: str | None = None
    # An error that the printer reports, exactly as it sent it. The app never guesses its meaning.
    error_code: str | None = None
    job: ObservedJob | None
    # Counts the prints that the provider can tell apart without a name. Another number is another
    # print, also under the same name; None when the provider does not count them.
    print_number: int | None = None
    # The print may have begun before the first look that says which one it is.
    start_unseen: bool = False
    progress_pct: Reading[float]
    remaining_s: Reading[int]
    nozzle_c: Reading[float]
    bed_c: Reading[float]
    channels: Reading[tuple[ObservedChannel, ...]]
    diagnostics: tuple[str, ...] = ()
    # Why there is no status, when the printer said so itself. The app then tries again later.
    problem: ConnectionProblem | None = None


@dataclass(frozen=True)
class CameraFrame:
    # Server receipt. A device time, when there is one, is information only.
    received_at: datetime
    device_time: datetime | None
    media_type: str
    data: bytes
    # Same key, same picture: a frozen feed repeats it and must not count as a new frame.
    frame_key: str
    simulated: bool


class ProviderDataError(Exception):
    """The printer answered, but not in a shape, format or size the app accepts."""


class PrinterObserver(Protocol):
    """A provider plugin. It can look, never act.

    Every call ends within a limited time and reads a limited amount, whatever the printer does:
    one worker watches all printers. ``bounded_http`` does both for a provider that uses HTTP.
    """

    def describe(self) -> ProviderDescription: ...

    def observe(self) -> PrinterObservation: ...

    def fetch_frame(self) -> CameraFrame | None:
        """The newest frame, or None while the camera gives none."""
        ...

    def close(self) -> None: ...


class ResumableObserver(Protocol):
    """A provider that remembers something between restarts, such as the replay's cursor.

    After a failed ``observe`` it is asked too, so its state must then still say what was read.
    """

    def resume_state(self) -> dict[str, str | int]:
        """Stored with the printer in the same transaction as the result of the look."""
        ...


@dataclass(frozen=True)
class RaisedFinding:
    """A finding that arrives already made, such as the replay's scripted camera examples.

    It is shown as scripted; the app did not detect anything.
    """

    event_key: str
    incident_name: str
    job_external_id: str | None
    observed_at: datetime
    detail: str
    score: float | None
    # None: the source doesn't say which sort of problem it is.
    problem: CameraProblem | None = None


class FindingSource(Protocol):
    def raised_findings(self) -> tuple[RaisedFinding, ...]:
        """Every finding up to the current observation. Repeats are expected."""
        ...


@dataclass(frozen=True)
class AttemptContent:
    """The copies of one part revision in an attempt, and how they turned out.

    Both are None until the owner confirms; the form only suggests numbers. Together they never
    exceed ``copies``, the rest is "not checked". One plate can end with good copies of one part
    and failed copies of another. A good copy can be marked failed days later: progress drops,
    grams never move.
    """

    revision_id: UUID
    copies: int
    good: int | None
    failed: int | None


@dataclass(frozen=True)
class ActiveAttempt:
    """The job on the bed right now, for detection and planning."""

    attempt_id: UUID
    printer_id: UUID
    label: str | None
    plate_id: UUID | None
    contents: tuple[AttemptContent, ...]
    planned_run_id: UUID | None
    simulated: bool
    started_at: datetime | None
    expected_finish_at: datetime | None
    # False: ``contents`` is only the known part, possibly nothing. Never read that as 0 copies.
    contents_known: bool = False
    progress_pct: Reading[float] = field(
        default_factory=lambda: Reading[float](state=SignalState.UNKNOWN)
    )

    @property
    def slots_id(self) -> UUID:
        """The slots that it prints from."""
        return slots_id(self.printer_id, simulated=self.simulated)


@dataclass(frozen=True)
class AttemptSummary:
    """What planning needs to know about a try. Usage is confirmed separately, by the owner."""

    attempt_id: UUID
    planned_run_id: UUID | None
    plate_id: UUID | None
    contents: tuple[AttemptContent, ...]
    origin: AttemptOrigin
    state: AttemptState
    simulated: bool
    started_at: datetime | None
    ended_after: datetime | None
    ended_by: datetime | None
    usage_confirmed: bool
    # When the app first knew of it, on the server's clock. Also of a print of the recorded demo.
    recorded_at: datetime
    owner_result: OwnerResult | None = None
    outside_plan: bool = False
    # False: ``contents`` is only the known part, possibly nothing. Count this plate as unknown,
    # never as 0 good copies.
    contents_known: bool = False
    # Confirmed spool identities for a print logged by hand, even if some grams are unknown.
    used_spool_ids: frozenset[UUID] = frozenset()
    start_grams: Decimal | None = None


# --- What happened during a print -----------------------------------------------------------------


@dataclass(frozen=True)
class StretchOfPrint:
    """A time during a print in which something was different.

    ``values``: of a sudden change ``nozzle_before_c``, ``nozzle_now_c``, ``finish_before_at`` and
    ``finish_now_at``, those that changed; of an error its ``code``.
    """

    id: UUID
    kind: StretchKind
    began_at: datetime
    ended_at: datetime | None  # None: it still goes on
    values: Mapping[str, str | None]


# --- Prints that still hold filament --------------------------------------------------------------


class PrintEnd(StrEnum):
    RUNNING = "running"
    ENDED = "ended"
    # Paused, preparing or no fresh status. It counts as still printing.
    NOT_KNOWN = "not_known"


@dataclass(frozen=True)
class SpoolOfPrint:
    """A spool that a print uses or may use, since ``joined_at``."""

    spool_id: UUID
    # False: nobody knows which spool it is, and this is one of those it may be.
    is_certain: bool
    # The start of the print, or the moment the spool was changed. None: unknown.
    joined_at: datetime | None


@dataclass(frozen=True)
class PrintFilament:
    """One colour of a print of which the grams on its spool aren't known yet."""

    channel: int | None  # None: the printer didn't say which slot
    spools: tuple[SpoolOfPrint, ...]
    # The current estimate of the linked plate, for the filament that is on the spool. None: there
    # is none, or the spool was changed during the print. Then the whole spool is in use.
    estimate_g: Decimal | None
    waste_missing: bool = False
    # Confirmed with "Don't know yet".
    is_confirmed: bool = False


@dataclass(frozen=True)
class UnsettledPrint:
    """A print that runs, or ended, while not all of its grams are confirmed."""

    attempt_id: UUID
    name: str | None
    end: PrintEnd
    is_demo: bool  # a sample print uses sample spools, any other print uses the owner's own
    planned_run_id: UUID | None
    plate_id: UUID | None
    revision_ids: tuple[UUID, ...]
    started_at: datetime | None
    # The last moment it was certainly running, and the latest at which it can have ended.
    seen_running_until: datetime | None
    ended_by: datetime | None
    # The owner said how it ended and what it used, at least in part.
    usage_confirmed: bool
    filaments: tuple[PrintFilament, ...]
    # None: the print was logged without a printer.
    printer_name: str | None = None


# --- The printer that the app follows -------------------------------------------------------------


class SourceKind(StrEnum):
    OFF = "off"
    DEMO = "demo"  # the recorded demo
    OWN = "own"


@dataclass(frozen=True)
class SourceState:
    kind: SourceKind
    printer_id: UUID | None  # None: off, or never looked at yet
    # The time there: the step a recording is at, the real time otherwise.
    now: datetime
    # The slots there are. The owner's four always, with those that the printer last reported
    # beyond them, also when it is offline. Of the recorded demo: what its recording reported.
    channels: tuple[int, ...] = ()
    # Only of the recorded demo: it has slots, or may have, but never said which. What is in them
    # is unknown then, not empty.
    has_unreported_slots: bool = False

    @property
    def slots_id(self) -> UUID:
        """For every question to ``spools`` about what is in the slots."""
        return slots_id(self.printer_id, simulated=self.kind is SourceKind.DEMO)


@dataclass(frozen=True)
class ReportedSlot:
    """A slot as the printer last reported it. It never proves which spool is in it."""

    channel: int
    colour_name: str | None  # None: it didn't say
    is_active: bool


@dataclass(frozen=True)
class ReportedSlots:
    """What the followed printer last said about its slots, and how old that is.

    ``slots`` is empty while it never said. Only with ``is_fresh`` is the active slot the one in
    use now; otherwise it was in use at ``observed_at``.
    """

    source: SourceState
    # The present moment for slot changes: the furthest one of a recording, else the real time.
    changes_now: datetime
    slots: tuple[ReportedSlot, ...] = ()
    observed_at: datetime | None = None
    is_fresh: bool = False

    @property
    def active_channel(self) -> int | None:
        return next((slot.channel for slot in self.slots if slot.is_active), None)


# --- Weighing after a print -----------------------------------------------------------------------


@dataclass(frozen=True)
class PrintAnswers:
    """What a weighing has to know about a print before it can say what the print used."""

    attempt_id: UUID
    name: str | None
    is_running: bool
    started_at: datetime | None
    # False: the printer never said how it ended, and neither did the owner.
    result_known: bool
    # "Is it the same print?" waits for an answer.
    same_print_open: bool
    usage_confirmed: bool
    simulated: bool
    # Whether its printer says right now what it is doing. Only without that can the owner know
    # better that a running print has ended.
    status_is_fresh: bool


@dataclass(frozen=True)
class WeighedPrint:
    """A weighing saved with "Yes, that print used it".

    ``used_g`` None: the print was confirmed in the meantime, so only the weighing was saved.
    ``is_complete`` False: another spool of the print still waits for its grams.
    """

    attempt_id: UUID
    name: str | None
    reading: ReadingResult
    used_g: Decimal | None
    is_complete: bool


# --- What an alert shows --------------------------------------------------------------------------


@dataclass(frozen=True)
class PrintInAlert:
    """A print as an alert shows it, by the names of now."""

    attempt_id: UUID
    name: str | None
    models: tuple[LinkedItem, ...]
    parts: tuple[LinkedItem, ...]
    is_running: bool
    # How it ended by the printer, or by the owner for a print logged by hand.
    state: AttemptState
    # The last time it was seen printing, and the first after its end: the same moment when the end
    # was seen. Both None while it runs.
    ended_after: datetime | None
    ended_by: datetime | None
    # What the owner said about it: an ``OwnerResult``.
    result: str | None


@dataclass(frozen=True)
class PrinterInAlert:
    """What a printer last said, with its age. ``status`` None: it never gave one."""

    status: str | None
    progress_pct: float | None
    nozzle_c: float | None
    reported_at: datetime | None
    is_fresh: bool
    has_camera: bool
    last_picture_at: datetime | None
    is_picture_fresh: bool
