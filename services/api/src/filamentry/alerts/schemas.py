"""Request and response shapes of the alert routes. Kinds and states are codes, not copy."""

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel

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


class SeenRequest(BaseModel):
    seen: bool
    # As the owner's page showed it. An alert that became new again since then stays new.
    new_since: UtcInstant


class AllSeenRequest(BaseModel):
    as_of: UtcInstant


class AllSeenResult(BaseModel):
    changed: int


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
