"""Public functions of the alerts module. Other modules call these, never the tables."""

from datetime import datetime

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.alerts.contracts import AlertSignal, ReportedAlert
from filamentry.alerts.models import Finding, Incident
from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id


def report(session: Session, signal: AlertSignal) -> ReportedAlert:
    """Records a finding once and groups it under its incident. Safe to repeat."""
    now = utc_now()
    created_incident_id = session.execute(
        insert(Incident)
        .values(
            id=new_id(),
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
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing(index_elements=[Incident.incident_key])
        .returning(Incident.id)
    ).scalar_one_or_none()
    incident_id = (
        created_incident_id
        or session.execute(
            select(Incident.id).where(Incident.incident_key == signal.incident_key)
        ).scalar_one()
    )
    new_finding = (
        session.execute(
            insert(Finding)
            .values(
                id=new_id(),
                finding_key=signal.finding_key,
                incident_id=incident_id,
                detail=signal.detail,
                observed_at=signal.observed_at,
                evidence=signal.evidence,
                created_at=now,
            )
            .on_conflict_do_nothing(index_elements=[Finding.finding_key])
            .returning(Finding.id)
        ).scalar_one_or_none()
        is not None
    )

    if new_finding and created_incident_id is None:
        # greatest(): a late, older finding never moves the incident back in time.
        session.execute(
            update(Incident)
            .where(Incident.id == incident_id)
            .values(
                last_observed_at=func.greatest(Incident.last_observed_at, signal.observed_at),
                updated_at=now,
            )
        )

    return ReportedAlert(
        incident_id=incident_id,
        new_finding=new_finding,
        new_incident=created_incident_id is not None,
    )


def resolve(session: Session, incident_key: str, at: datetime) -> None:
    """The problem ended by itself, for example the camera came back. Safe to repeat."""
    session.execute(
        update(Incident)
        .where(Incident.incident_key == incident_key, Incident.resolved_at.is_(None))
        .values(resolved_at=at, updated_at=utc_now())
    )
