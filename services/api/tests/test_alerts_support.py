"""Shared helpers of the alert tests: synthetic findings on a made-up clock."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.alerts import grouping
from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity
from filamentry.alerts.models import Incident
from filamentry.core.clock import utc_now
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt

START = datetime(2026, 1, 15, 17, tzinfo=UTC)


def at(minutes: float) -> datetime:
    return START + timedelta(minutes=minutes)


def signal(
    category: AlertCategory,
    minute: float,
    *,
    key: str | None = None,
    attempt_id: UUID | None = None,
    title: str = "Synthetic finding",
) -> AlertSignal:
    incident_key = key or f"{category}:{attempt_id or 'printer'}"

    return AlertSignal(
        finding_key=f"{incident_key}:{minute}",
        incident_key=incident_key,
        category=category,
        severity=Severity.WARNING,
        title=title,
        detail="Synthetic detail.",
        observed_at=at(minute),
        attempt_id=attempt_id,
        simulated=True,
    )


def running_print(session: Session) -> UUID:
    """A print that a mute can wait for."""
    attempt = Attempt(origin=AttemptOrigin.MANUAL, state=AttemptState.RUNNING)
    session.add(attempt)
    session.flush()

    return attempt.id


def temperatures(incident: Incident) -> dict[str, float]:
    """What a temperature alert compared, without the times and names beside it."""
    return {name: incident.evidence[name] for name in ("nozzle_c", "before_c")}


def close_by_owner(session: Session, incident_id: UUID) -> None:
    """An alert the owner is done with, as "Looks fine" leaves a possible problem.

    No screen closes another kind by itself, but the rules for a closed one hold for all of them.
    """
    session.flush()
    incident = session.get_one(Incident, incident_id)
    now = utc_now()
    incident.resolved_at = now
    incident.closed_by = grouping.OWNER
    incident.handled_at = incident.handled_at or now
    session.flush()
