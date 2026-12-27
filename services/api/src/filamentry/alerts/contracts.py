"""How other modules report something the owner should see."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Never
from uuid import UUID

from filamentry.activity.contracts import LinkedItem
from filamentry.core.errors import DomainError


class AlertCategory(StrEnum):
    VISUAL_FAILURE = "visual_failure"  # a possible problem seen by the camera; needs a look
    PRINTER_FAILURE = "printer_failure"  # reported by the printer itself
    NEEDS_ATTENTION = "needs_attention"  # paused or waiting for the owner
    CAMERA_INTERRUPTED = "camera_interrupted"
    TELEMETRY_INTERRUPTED = "telemetry_interrupted"
    TEMPERATURE = "temperature"
    FINISH_SHIFTED = "finish_shifted"
    LOW_STOCK = "low_stock"
    PRINT_FINISHED = "print_finished"
    PRINT_ENDED_UNKNOWN = "print_ended_unknown"  # it ended, but nobody saw how
    PRINT_CANCELLED = "print_cancelled"  # not a failure: recorded quietly
    VISIT_MOVED = "visit_moved"  # the next needed visit left its planned window
    FOLDER_OUT_OF_REACH = "folder_out_of_reach"  # a watched folder, or a share in it, for a day


class AlertKind(StrEnum):
    """What the owner filters and mutes. Several categories can share a kind."""

    POSSIBLE_PROBLEM = "possible_problem"
    PRINTER_FAILURE = "printer_failure"
    NEEDS_ATTENTION = "needs_attention"
    TEMPERATURE = "temperature"
    CAMERA = "camera"
    STATUS = "status"
    HOURS = "hours"
    FILAMENT = "filament"
    ENDED = "ended"
    FOLDERS = "folders"


KIND_OF_CATEGORY = {
    AlertCategory.VISUAL_FAILURE: AlertKind.POSSIBLE_PROBLEM,
    AlertCategory.PRINTER_FAILURE: AlertKind.PRINTER_FAILURE,
    AlertCategory.NEEDS_ATTENTION: AlertKind.NEEDS_ATTENTION,
    AlertCategory.TEMPERATURE: AlertKind.TEMPERATURE,
    AlertCategory.CAMERA_INTERRUPTED: AlertKind.CAMERA,
    AlertCategory.TELEMETRY_INTERRUPTED: AlertKind.STATUS,
    AlertCategory.FINISH_SHIFTED: AlertKind.HOURS,
    AlertCategory.VISIT_MOVED: AlertKind.HOURS,
    AlertCategory.LOW_STOCK: AlertKind.FILAMENT,
    AlertCategory.PRINT_FINISHED: AlertKind.ENDED,
    AlertCategory.PRINT_ENDED_UNKNOWN: AlertKind.ENDED,
    AlertCategory.PRINT_CANCELLED: AlertKind.ENDED,
    AlertCategory.FOLDER_OUT_OF_REACH: AlertKind.FOLDERS,
}


# The categories that say a print is over.
PRINT_END_CATEGORIES = frozenset(
    {
        AlertCategory.PRINTER_FAILURE,
        AlertCategory.PRINT_FINISHED,
        AlertCategory.PRINT_ENDED_UNKNOWN,
        AlertCategory.PRINT_CANCELLED,
    }
)


class Severity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class PrinterSource(StrEnum):
    """Which printer the app follows. ``demo`` is the recorded demo, ``cc2`` the owner's own."""

    DEMO = "demo"
    CC2 = "cc2"
    OFF = "off"


class CameraProblem(StrEnum):
    """The sorts of problem that a picture can show."""

    LOOSE_STRANDS = "loose_strands"
    LIFTED_CORNER = "lifted_corner"
    PART_MOVED = "part_moved"


# Below the folder for pictures. Only ``alerts`` writes and deletes there.
PICTURES_FOLDER = "alerts"


class AlertPictureOrigin(StrEnum):
    """Where a picture came from. It stays with the picture, whatever the source is later."""

    OWN_PRINTER = "own_printer"
    RECORDING = "recording"


class PictureGone(StrEnum):
    TIME = "time"
    OWNER = "owner"


@dataclass(frozen=True)
class AlertPicture:
    """The picture of a finding, handed over with it: ``alerts`` keeps its own copy."""

    data: bytes
    media_type: str
    taken_at: datetime  # on the clock of its source
    origin: AlertPictureOrigin
    score: float | None = None


@dataclass(frozen=True)
class AlertSignal:
    """One finding. ``finding_key`` deduplicates; ``incident_key`` groups findings.

    Reporting a finding twice changes nothing. Several findings with one incident key make one
    incident and at most one notification. Keys name the problem ("camera:<printer id>"), not the
    occurrence: after ``resolve`` the same key can reopen the incident or open a new one, by the
    rules of its category.

    ``observed_at`` is when the finding was made; ``started_at`` is when the problem began, if
    that was earlier (an outage begins with the last good reading).

    ``about`` are the things the history finds it under, with their names of that moment: the print
    (kind ``attempt``), its models and, for filament, the spool. With ``has_own_entry`` whoever
    reports it writes the history entry about it, so this module doesn't.

    ``problem`` is what a picture shows, when that is known. ``printer_answered`` is for a camera
    that is lost while the printer itself still gives its status.

    ``picture`` is what the finding was seen in. It isn't kept yet: the store comes with the alert
    pictures (slice alerts-api).
    """

    finding_key: str
    incident_key: str
    category: AlertCategory
    severity: Severity
    title: str
    detail: str
    observed_at: datetime
    printer_id: UUID | None = None
    attempt_id: UUID | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    simulated: bool = False
    started_at: datetime | None = None
    about: tuple[LinkedItem, ...] = ()
    has_own_entry: bool = False
    problem: CameraProblem | None = None
    printer_answered: bool = False
    picture: AlertPicture | None = None


@dataclass(frozen=True)
class ReportedAlert:
    incident_id: UUID
    new_finding: bool
    new_incident: bool


@dataclass(frozen=True)
class OpenAlert:
    """What the reporting module may know about a problem that was not seen to end."""

    incident_id: UUID
    evidence: dict[str, Any]
    # Set while the problem is gone but the incident has not closed yet.
    back_since: datetime | None


@dataclass(frozen=True)
class VisitForecast:
    """The next time the owner is needed at the printer, against the window it was planned in.

    ``visit_key`` names the planned visit and stays the same while its forecast moves.
    """

    visit_key: str
    window_start_at: datetime
    window_end_at: datetime
    needed_at: datetime
    observed_at: datetime
    printer_id: UUID | None = None
    attempt_id: UUID | None = None
    simulated: bool = False


# --- Until every route is built -------------------------------------------------------------------


class NotBuiltYetError(DomainError):
    """The answer of a route whose shape is agreed but which has no code yet: never made-up data.

    For the routes of ``alerts``, ``inbox`` and ``ai``. It goes with the last of them.
    """

    status = 501
    code = "not_built_yet"
    title = "This part isn't built yet"


def not_built_yet() -> Never:
    raise NotBuiltYetError("This part of Filamentry isn't built yet.")
