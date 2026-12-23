"""Shared helpers of the alert tests: synthetic findings on a made-up clock."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity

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
