"""Shapes of the inbox. Texts of alerts were made by ``alerts``; states and buttons are codes."""

from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from filamentry.alerts.contracts import (
    AlertCategory,
    AlertKind,
    AlertPictureOrigin,
    CameraProblem,
    PictureGone,
)
from filamentry.core.pagination import Page
from filamentry.core.quantities import UtcInstant


class InboxWhen(StrEnum):
    TODAY = "today"  # the normal view
    DAYS_7 = "7d"
    DAYS_30 = "30d"
    ALL = "all"


class InboxGroup(StrEnum):
    """Where a row stands in the normal view."""

    LARGE = "large"
    ALSO = "also"
    CLOSED = "closed"


class InboxStatus(StrEnum):
    """The words behind a row (D7, "Inbox order")."""

    OPEN = "open"
    BACK = "back"  # closes after 60 s without problems
    CLOSED_BY_ITSELF = "closed_by_itself"
    PAUSED_WATCHING = "paused_watching"
    NO_LONGER_WATCHED = "no_longer_watched"
    TO_LOOK_AT = "to_look_at"
    NOT_REVIEWED = "not_reviewed"
    SAW_IT_TOO = "saw_it_too"
    LOOKS_FINE = "looks_fine"
    RESULT_NOTED = "result_noted"
    TO_CONFIRM = "to_confirm"
    MUTED = "muted"


class InboxAction(StrEnum):
    """The one button of a row. ``None``: only its details."""

    REVIEW = "review"
    NOTE_RESULT = "note_result"
    SAY_HOW_IT_WENT = "say_how_it_went"
    ENTER_FILAMENT = "enter_filament"
    CONFIRM_PRINT = "confirm_print"
    SHOW_PRINT = "show_print"
    OPEN_PRINTER = "open_printer"
    CONNECTION_DETAILS = "connection_details"
    OPEN_PLAN = "open_plan"
    SEE_FIXES = "see_fixes"
    WEIGH_SPOOL = "weigh_spool"
    SEE_NEW_PLAN = "see_new_plan"


class InboxSubject(BaseModel):
    """What an alert is about, with its present name."""

    kind: str  # attempt, model, part, spool
    id: UUID
    name: str
    code: str | None  # of a spool


class InboxPicture(BaseModel):
    id: UUID
    taken_at: UtcInstant
    score: float | None
    origin: AlertPictureOrigin
    is_after_alert: bool
    gone_at: UtcInstant | None
    gone_why: PictureGone | None


class InboxRow(BaseModel):
    id: UUID
    kind: AlertKind
    category: AlertCategory
    problem: CameraProblem | None
    title: str
    text: str
    group: InboxGroup
    status: InboxStatus
    action: InboxAction | None
    # What the button is about, such as the spool to weigh.
    action_subject: InboxSubject | None
    # When the problem started; for a reopened one the start of the newest period.
    started_at: UtcInstant
    # Older than today on the clock of its source: the page shows its day.
    is_today: bool
    is_new: bool
    is_to_look_at: bool
    is_demo: bool
    # Send this back when marking it as seen or new.
    periods: int
    attempt_id: UUID | None
    subjects: list[InboxSubject]
    # The newest one that is still kept.
    picture: InboxPicture | None


class InboxKindCount(BaseModel):
    kind: AlertKind
    count: int
    is_muted: bool


class InboxPage(Page[InboxRow]):
    """Sorted by the server. Counts are for the other filters that are on."""

    # False: one list, newest first, without groups.
    has_groups: bool
    kind_counts: list[InboxKindCount]
    to_look_at_count: int
    all_count: int
    new_count: int
    failures_while_muted: int
    # The period without the other filters: "3 of 11 alerts".
    period_total: int
    # False: there never was an alert.
    has_any: bool
    as_of: UtcInstant


class InboxGap(BaseModel):
    began_at: UtcInstant
    ended_at: UtcInstant


class InboxPeriod(BaseModel):
    started_at: UtcInstant
    ended_at: UtcInstant | None
    # When Filamentry wasn't running, not part of the duration.
    unwatched: list[InboxGap]


class PrinterKnows(BaseModel):
    """The printer's own report, with its age. ``state`` None: it never gave one."""

    state: str | None
    percent: int | None
    reported_at: UtcInstant | None
    is_fresh: bool


class RelatedAlert(BaseModel):
    id: UUID
    title: str
    started_at: UtcInstant


class InboxDetail(InboxRow):
    shown_periods: list[InboxPeriod]
    not_watched_from: UtcInstant | None
    # Values of its kind, such as the lowest temperature seen or the reference of a finish.
    facts: dict[str, Any]
    pictures: list[InboxPicture]  # in order of time
    # How many pictures it was seen in, also those that aren't kept.
    seen_in: int
    # None: as long as the print, or the demo data, or until the owner deletes them.
    pictures_kept_until: UtcInstant | None
    pictures_in_trial: int
    # "recording", "sample" or the name of the model. None: no detector.
    found_by: str | None
    printer: PrinterKnows | None
    # Its coverage is at ``GET /ai/detection/prints/{attempt_id}``: one place for a percentage.
    has_coverage: bool
    result_noted: str | None
    earlier_alert: RelatedAlert | None


class WatchedPrinter(BaseModel):
    """The words of the header, as a code."""

    state: str
    since: UtcInstant | None
    paused_until: UtcInstant | None


class WatchedCamera(BaseModel):
    has_camera: bool
    last_picture_at: UtcInstant | None
    is_fresh: bool


class WatchedDetection(BaseModel):
    is_on: bool
    # A ``DetectionBlock`` of ``ai``, such as "ai_off".
    blocked_by: str | None
    # The print that the percentage is about: this one, else the last one.
    attempt_id: UUID | None


class MutedKind(BaseModel):
    kind: AlertKind
    until: UtcInstant | None
    until_attempt_id: UUID | None


class Watched(BaseModel):
    """The side column: what is watched now."""

    printer: WatchedPrinter | None  # None: no printer connected
    camera: WatchedCamera | None
    detection: WatchedDetection
    kinds: int
    muted: list[MutedKind]
