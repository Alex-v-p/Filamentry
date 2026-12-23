"""Public functions of the alerts module. Other modules call these, never the tables."""

from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from filamentry.alerts.contracts import AlertSignal, ReportedAlert
from filamentry.alerts.models import Finding, Incident


def _lock_incident_key(session: Session, incident_key: str) -> None:
    """Reports and resolutions of one problem run one after the other until the commit."""
    session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"alerts:{incident_key}", 0)))
    )


def _open_incident(session: Session, incident_key: str) -> Incident | None:
    return session.execute(
        select(Incident).where(
            Incident.incident_key == incident_key, Incident.resolved_at.is_(None)
        )
    ).scalar_one_or_none()


def report(session: Session, signal: AlertSignal) -> ReportedAlert:
    """Records a finding once and groups it under the open incident with its key.

    A finding that was reported before changes nothing, also when its incident is resolved by now.
    A new finding after a resolution opens a new incident.
    """
    _lock_incident_key(session, signal.incident_key)
    known_incident_id = session.execute(
        select(Finding.incident_id).where(Finding.finding_key == signal.finding_key)
    ).scalar_one_or_none()

    if known_incident_id is not None:
        return ReportedAlert(known_incident_id, new_finding=False, new_incident=False)

    incident = _open_incident(session, signal.incident_key)
    is_new_incident = incident is None

    if incident is None:
        incident = Incident(
            incident_key=signal.incident_key,
            category=signal.category,
            severity=signal.severity,
            title=signal.title,
            detail=signal.detail,
            printer_id=signal.printer_id,
            attempt_id=signal.attempt_id,
            simulated=signal.simulated,
            first_observed_at=signal.observed_at,
            last_observed_at=signal.observed_at,
        )
        session.add(incident)
        session.flush()
    else:
        # A late, older finding never moves the incident back in time.
        incident.last_observed_at = max(incident.last_observed_at, signal.observed_at)

    session.add(
        Finding(
            finding_key=signal.finding_key,
            incident_id=incident.id,
            detail=signal.detail,
            observed_at=signal.observed_at,
            evidence=signal.evidence,
        )
    )
    session.flush()

    return ReportedAlert(incident.id, new_finding=True, new_incident=is_new_incident)


def resolve(session: Session, incident_key: str, at: datetime) -> None:
    """The problem ended by itself, for example the camera came back. Safe to repeat.

    A replayed recovery from before the current incident began does not close it.
    """
    _lock_incident_key(session, incident_key)
    session.execute(
        update(Incident)
        .where(
            Incident.incident_key == incident_key,
            Incident.resolved_at.is_(None),
            Incident.first_observed_at <= at,
        )
        .values(resolved_at=at)
        .execution_options(synchronize_session="fetch")
    )
