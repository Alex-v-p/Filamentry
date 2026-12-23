"""Which incident a finding belongs to: the rules that keep one problem one incident.

- One open incident per key.
- Possible problems, failures and print ends: one incident per print, also after it was closed.
- Outages, temperature and "needs you": one per period. Coming back soon after it closed
  reopens it.
- Finish and visit: one per planned visit, however often it moves out.
"""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.alerts import mutes
from filamentry.alerts.config import get_alert_settings
from filamentry.alerts.contracts import KIND_OF_CATEGORY, AlertCategory, AlertKind, AlertSignal
from filamentry.alerts.models import Incident, Period
from filamentry.core.clock import utc_now

PROBLEM = "problem"
OWNER = "owner"

PRINT_END_CATEGORIES = frozenset(
    {
        AlertCategory.PRINTER_FAILURE,
        AlertCategory.PRINT_FINISHED,
        AlertCategory.PRINT_ENDED_UNKNOWN,
        AlertCategory.PRINT_CANCELLED,
    }
)
_ONCE_PER_PRINT = PRINT_END_CATEGORIES | {AlertCategory.VISUAL_FAILURE}
_PER_PERIOD = frozenset(
    {
        AlertCategory.CAMERA_INTERRUPTED,
        AlertCategory.TELEMETRY_INTERRUPTED,
        AlertCategory.TEMPERATURE,
        AlertCategory.NEEDS_ATTENTION,
    }
)
_PER_VISIT = frozenset({AlertCategory.FINISH_SHIFTED, AlertCategory.VISIT_MOVED})


def latest_incident(session: Session, incident_key: str) -> Incident | None:
    return session.scalars(
        select(Incident)
        .where(Incident.incident_key == incident_key)
        .order_by(Incident.id.desc())
        .limit(1)
    ).first()


def latest_period(session: Session, incident: Incident) -> Period:
    return session.scalars(
        select(Period)
        .where(Period.incident_id == incident.id)
        .order_by(Period.started_at.desc(), Period.id.desc())
        .limit(1)
    ).one()


def _make_new(session: Session, incident: Incident) -> None:
    """Puts the dot back, unless the kind is muted. A failure is never taken as seen."""
    now = utc_now()
    kind = KIND_OF_CATEGORY[AlertCategory(incident.category)]
    stays_quiet = incident.category == AlertCategory.PRINT_CANCELLED or (
        kind in mutes.muted_kinds(session) and kind is not AlertKind.PRINTER_FAILURE
    )

    incident.new_since = now
    incident.handled_at = now if stays_quiet else None


def _add_period(session: Session, incident: Incident, signal: AlertSignal) -> None:
    started_at = signal.started_at or signal.observed_at
    incident.started_at = started_at
    session.add(Period(incident_id=incident.id, started_at=started_at))
    _make_new(session, incident)


def _open(session: Session, signal: AlertSignal) -> Incident:
    started_at = signal.started_at or signal.observed_at
    incident = Incident(
        incident_key=signal.incident_key,
        category=signal.category,
        severity=signal.severity,
        title=signal.title,
        detail=signal.detail,
        evidence=signal.evidence,
        printer_id=signal.printer_id,
        attempt_id=signal.attempt_id,
        simulated=signal.simulated,
        first_observed_at=started_at,
        started_at=started_at,
        last_observed_at=signal.observed_at,
        new_since=utc_now(),
    )
    _make_new(session, incident)
    session.add(incident)
    session.flush()
    session.add(Period(incident_id=incident.id, started_at=started_at))

    return incident


def _reopens(incident: Incident, signal: AlertSignal) -> bool:
    # What the owner closed stays closed.
    if incident.closed_by != PROBLEM or incident.resolved_at is None:
        return False

    if signal.category in _PER_VISIT:
        return True

    started_at = signal.started_at or signal.observed_at
    window = timedelta(seconds=get_alert_settings().reopen_s)

    return signal.category in _PER_PERIOD and started_at - incident.resolved_at <= window


def _take_newer(incident: Incident, signal: AlertSignal) -> None:
    """A late, older finding never moves the incident back in time."""
    if signal.observed_at < incident.last_observed_at:
        return

    incident.last_observed_at = signal.observed_at
    incident.title = signal.title
    incident.detail = signal.detail
    incident.evidence = signal.evidence


def place(session: Session, signal: AlertSignal) -> tuple[Incident, bool]:
    """The incident for a finding not seen before, and whether it is a new one.

    The caller holds the lock of the incident key.
    """
    incident = latest_incident(session, signal.incident_key)

    if incident is None:
        return _open(session, signal), True

    if incident.resolved_at is None:
        back_since = latest_period(session, incident).ended_at

        if back_since is not None and signal.observed_at > back_since:
            _add_period(session, incident, signal)

        _take_newer(incident, signal)

        return incident, False

    # Delivered late: it was seen before the problem ended, so it changes nothing else.
    if incident.closed_by == PROBLEM and signal.observed_at <= incident.resolved_at:
        return incident, False

    if signal.category in _ONCE_PER_PRINT and incident.attempt_id is not None:
        _take_newer(incident, signal)

        return incident, False

    if _reopens(incident, signal):
        incident.resolved_at = None
        incident.closed_by = None
        _add_period(session, incident, signal)
        _take_newer(incident, signal)

        return incident, False

    return _open(session, signal), True
