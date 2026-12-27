"""How other modules report something the owner should see."""

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal, Never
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


# One alert per period: the same problem soon after it closed reopens it (D7, "Kinds").
PERIOD_CATEGORIES = frozenset(
    {
        AlertCategory.CAMERA_INTERRUPTED,
        AlertCategory.TELEMETRY_INTERRUPTED,
        AlertCategory.TEMPERATURE,
        AlertCategory.NEEDS_ATTENTION,
    }
)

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


class AlertCode(StrEnum):
    """Which sentence the title and the text of an alert are made with (``words.py``).

    Without a code an alert keeps the title and text it was reported with.
    """

    LOOSE_STRANDS = CameraProblem.LOOSE_STRANDS.value
    LIFTED_CORNER = CameraProblem.LIFTED_CORNER.value
    PART_MOVED = CameraProblem.PART_MOVED.value
    CAMERA_LOST = "camera_lost"
    STATUS_LOST = "status_lost"
    PRINTER_PAUSED = "printer_paused"
    NOZZLE_DROPPED = "nozzle_dropped"
    FINISH_MOVED = "finish_moved"
    VISIT_MOVED = "visit_moved"
    PRINT_FAILED = "print_failed"
    PRINT_FINISHED = "print_finished"
    RESULT_UNKNOWN = "result_unknown"
    PRINT_CANCELLED = "print_cancelled"
    SPOOL_SHORT = "spool_short"
    WEIGH_SPOOL = "weigh_spool"
    ROOM_IN_PLAN = "room_in_plan"


class PrintedMeanwhile(StrEnum):
    """Whether something was printing while there was no camera picture."""

    NO = "no"
    # Nobody knows: the status was lost too, or Filamentry wasn't looking.
    UNKNOWN = "unknown"
    YES = "yes"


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

    ``picture`` is what the finding was seen in. ``alerts`` keeps its own copy, so the caller's may
    go.

    With a ``code``, or a ``problem``, the title and the text are made from the ``evidence`` and
    follow what happens later; ``title`` and ``detail`` then don't count. ``words.py`` says which
    values it reads.

    ``is_scripted``: it came with the recording, no detector made it. ``subject_id`` is a reminder
    or a plate that was left out.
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
    code: AlertCode | None = None
    is_scripted: bool = False
    spool_id: UUID | None = None
    subject_id: UUID | None = None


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
    # When the newest period began.
    began_at: datetime


@dataclass(frozen=True)
class VisitForecast:
    """The next time the owner is needed at the printer, against the window it was planned in.

    ``visit_key`` names the planned visit and stays the same while its forecast moves. With
    ``attempt_id`` the visit is the end of that print; ``about`` then names it.
    """

    visit_key: str
    window_start_at: datetime
    window_end_at: datetime
    needed_at: datetime
    observed_at: datetime
    printer_id: UUID | None = None
    attempt_id: UUID | None = None
    simulated: bool = False
    about: tuple[LinkedItem, ...] = ()


@dataclass(frozen=True)
class SpoolSubject:
    """The spool that an alert about the plan is about, by its name and code of this moment.

    ``print`` is the print that a reminder waited for. ``simulated`` follows the plate or the print:
    a demo print only uses demo spools.
    """

    spool_id: UUID
    name: str
    code: str
    print: LinkedItem | None = None
    simulated: bool = False


type ReminderEnd = Literal["weighed", "confirmed"]
type RoomEnd = Literal["planned", "kept_out", "no_longer_fits"]


# --- What the inbox reads -------------------------------------------------------------------------


@dataclass(frozen=True)
class Stretch:
    """One time that the problem was there. ``unwatched``: when Filamentry itself wasn't running."""

    began_at: datetime
    ended_at: datetime | None
    unwatched: tuple[tuple[datetime, datetime], ...] = ()


@dataclass(frozen=True)
class AlertFacts:
    """What the title and text of one alert are made from."""

    code: AlertCode
    evidence: dict[str, Any]
    stretches: tuple[Stretch, ...]
    # The first and the newest time it was seen, and how often, for a possible problem.
    first_seen_at: datetime
    last_seen_at: datetime
    seen_in: int
    is_closed: bool
    # "problem", "owner", "monitoring_paused" or "no_longer_watched".
    closed_by: str | None
    not_watched_from: datetime | None
    is_scripted: bool
    has_print: bool


@dataclass(frozen=True)
class AlertNames:
    """What the things of an alert are called now. A spool always with its code."""

    print: str | None = None
    spool: str | None = None
    plate: str | None = None


@dataclass(frozen=True)
class KeptPicture:
    """A picture of an alert, also when its file is gone. ``seen_by_finding`` False: "Picture after
    the alert"."""

    id: UUID
    taken_at: datetime
    score: float | None
    origin: AlertPictureOrigin
    seen_by_finding: bool
    media_type: str
    sha256: str
    gone_at: datetime | None
    gone_why: PictureGone | None


@dataclass(frozen=True)
class PictureForTrial:
    """A picture of an alert, for ``ai`` to copy. Only one of an own printer may go into a trial of
    the owner."""

    data: bytes
    media_type: str
    taken_at: datetime
    origin: AlertPictureOrigin
    sha256: str


class AlertGroup(StrEnum):
    """Where an alert stands in the normal view of the inbox."""

    LARGE = "large"
    ALSO = "also"
    CLOSED = "closed"


@dataclass(frozen=True)
class AlertRecord:
    """One alert as the inbox shows it. ``title`` and ``text`` are those of when it last changed;
    with ``facts`` they can be made again with the names of now (``service.words_of``)."""

    id: UUID
    category: AlertCategory
    title: str
    text: str
    facts: AlertFacts | None
    evidence: dict[str, Any]
    about: tuple[LinkedItem, ...]
    printer_id: UUID | None
    attempt_id: UUID | None
    spool_id: UUID | None
    subject_id: UUID | None
    simulated: bool
    is_scripted: bool
    started_at: datetime
    stretches: tuple[Stretch, ...]
    # How often it became news. The page sends it back when it marks the alert.
    periods: int
    is_closed: bool
    closed_by: str | None
    # The problem is gone, but not for long enough to close.
    is_back: bool
    not_watched_from: datetime | None
    is_today: bool
    is_new: bool
    is_to_look_at: bool
    is_muted: bool
    answer: str | None
    is_result_noted: bool
    group: AlertGroup
    pictures: tuple[KeptPicture, ...]
    seen_in: int

    @property
    def kind(self) -> AlertKind:
        return KIND_OF_CATEGORY[self.category]


@dataclass(frozen=True)
class AlertSearch:
    """What the inbox asks for. Every field narrows the list; the defaults leave it open.

    One of ``today``, ``last_days`` and the two days is the period. Days are local ones and both
    included. ``matching``: only these alerts, those that the search words were found in.
    """

    kinds: tuple[AlertKind, ...] = ()
    # Today by the clock of its source, and everything older that is still new or going on.
    today: bool = False
    # Calendar days, today included, by the time that the row shows.
    last_days: int | None = None
    first_day: date | None = None
    last_day: date | None = None
    to_look_at: bool = False
    matching: Collection[UUID] | None = None
    # The normal view: the large alert, the open ones, the closed ones. Else newest first.
    is_grouped: bool = False
    limit: int = 24
    offset: int = 0


@dataclass(frozen=True)
class FoundAlerts:
    """One page, and the counts beside the filters: each for the other filters that are on."""

    alerts: tuple[AlertRecord, ...]
    total: int
    kind_counts: Mapping[AlertKind, int]
    muted_kinds: frozenset[AlertKind]
    to_look_at_count: int
    # Without "To look at".
    all_count: int
    new_count: int
    failures_while_muted: int
    # The period without any other filter.
    period_total: int
    has_any: bool
    as_of: datetime


@dataclass(frozen=True)
class AlertText:
    """What the words of a search are looked for in, besides the names that others know."""

    alert_id: UUID
    title: str
    text: str
    attempt_id: UUID | None
    spool_id: UUID | None


@dataclass(frozen=True)
class AlertDetails:
    alert: AlertRecord
    # When its pictures go by time. None: not by time, or there are none.
    pictures_kept_until: datetime | None
    pictures_in_trial: int
    # Of a reported failure: the newest possible problem that the camera saw in that print.
    earlier: AlertRecord | None


@dataclass(frozen=True)
class MutedUntil:
    """Both empty: until the owner turns the kind on again."""

    kind: AlertKind
    until: datetime | None
    until_attempt_id: UUID | None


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
