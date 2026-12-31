"""Request and response shapes of the alert routes. Kinds and states are codes, not copy."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, Field

from filamentry.alerts.contracts import AlertCategory, AlertKind, Severity
from filamentry.core.pagination import Page
from filamentry.core.quantities import UtcInstant


class AlertState(StrEnum):
    OPEN = "open"
    BACK = "back"  # the problem is gone, but not for long enough to close
    CLOSED = "closed"


class ClosedBy(StrEnum):
    PROBLEM = "problem"
    OWNER = "owner"
    MONITORING_PAUSED = "monitoring_paused"
    NO_LONGER_WATCHED = "no_longer_watched"  # an own printer that left


class AlertAnswer(StrEnum):
    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"


class AlertView(BaseModel):
    id: UUID
    kind: AlertKind
    category: AlertCategory
    severity: Severity
    title: str
    detail: str
    # Values of the newest finding, for the screen's own wording.
    evidence: dict[str, Any]
    printer_id: UUID | None
    attempt_id: UUID | None
    simulated: bool
    # A sample alert: it gets the mark "Demo" while the marks show.
    is_demo: bool
    first_observed_at: datetime
    started_at: datetime
    last_observed_at: datetime
    resolved_at: datetime | None
    state: AlertState
    back_since: datetime | None
    closed_by: ClosedBy | None
    is_new: bool
    # When it last became new. Send this back with "mark as seen".
    new_since: datetime
    answer: AlertAnswer | None
    is_muted: bool
    # How often the problem was there, for "lost twice".
    period_count: int


class AlertPeriod(BaseModel):
    started_at: datetime
    ended_at: datetime | None


class AlertFinding(BaseModel):
    id: UUID
    observed_at: datetime
    detail: str
    evidence: dict[str, Any]


class AlertDetail(AlertView):
    # The newest ones, oldest first; ``period_count`` counts all of them.
    periods: list[AlertPeriod]
    finding_count: int
    # The newest ones, oldest first.
    findings: list[AlertFinding]


class KindCount(BaseModel):
    kind: AlertKind
    count: int


class AlertList(Page[AlertView]):
    kind_counts: list[KindCount]
    # Send this back with "mark all as seen".
    as_of: datetime


class AlertSummary(BaseModel):
    new_count: int
    failures_while_muted: int
    actionable_count: int
    as_of: UtcInstant


class SeenRequest(BaseModel):
    seen: bool
    # As the owner's page showed it. An alert that became new again since then stays new.
    new_since: UtcInstant


class AllSeenRequest(BaseModel):
    as_of: UtcInstant


class AllSeenResult(BaseModel):
    changed: int
    # Older idempotency records, and snapshots with no changes, have no event to undo.
    event_id: UUID | None = None


class AnswerRequest(BaseModel):
    answer: AlertAnswer | None


class AlertReference(BaseModel):
    id: UUID


class KindChoiceView(BaseModel):
    kind: AlertKind
    muted: bool
    muted_until: datetime | None
    until_attempt_id: UUID | None
    version: int


class KindChoiceRequest(BaseModel):
    muted: bool
    until: UtcInstant | None = None
    attempt_id: UUID | None = None
    version: int


# ── Marking exactly these alerts, one or many ───────────────────────────────────────────────────
class ShownAlert(BaseModel):
    """An alert as the page showed it. With more periods by now it stays as it is."""

    id: UUID
    periods: Annotated[int, Field(ge=1)]


class MarksRequest(BaseModel):
    items: Annotated[list[ShownAlert], Field(min_length=1, max_length=1000)]
    seen: bool


class MarksResult(BaseModel):
    changed: int
    # Changed since the page was read, so they were left alone.
    left_alone: list[UUID]
    # The entry in Activity that "Undo" takes back; None when nothing changed.
    event_id: UUID | None


# ── Pictures of alerts ──────────────────────────────────────────────────────────────────────────
# 1, 7 or 30 days; None: until the owner deletes them.
KeepPictures = Annotated[int, Field(ge=86_400, le=2_592_000, multiple_of=86_400)] | None


class PictureKeepingView(BaseModel):
    keep_pictures_s: KeepPictures
    version: int


class PictureKeepingRequest(BaseModel):
    keep_pictures_s: KeepPictures
    version: int


class PictureKeepingPreview(BaseModel):
    """What would go at once with another choice."""

    alerts: int
    pictures: int


class PicturesDeleted(BaseModel):
    deleted: int
    # Copies of them that a trial has. Those stay.
    in_trial: int
