"""Which incident a finding belongs to: the rules that keep one problem one incident.

- One open incident per key.
- Possible problems, failures and print ends: one incident per print, also after it was closed.
- Outages, temperature and "needs you": one per period. Coming back soon after it closed
  reopens it. What the owner closed stays closed for as long as it was not seen to end.
- Finish and visit: one per planned visit, however often it moves out. A new forecast reopens
  one the owner closed.
"""

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.alerts import mutes, unwatched
from filamentry.alerts.config import get_alert_settings
from filamentry.alerts.contracts import (
    KIND_OF_CATEGORY,
    PRINT_END_CATEGORIES,
    AlertCategory,
    AlertKind,
    AlertSignal,
)
from filamentry.alerts.history import stored_item
from filamentry.alerts.models import Incident, Period
from filamentry.core.clock import utc_now

PROBLEM = "problem"
OWNER = "owner"
# Nobody is looking any more, so the end is unknown: the owner paused it, or the printer left.
MONITORING_PAUSED = "monitoring_paused"
NO_LONGER_WATCHED = "no_longer_watched"
END_UNSEEN = frozenset({MONITORING_PAUSED, NO_LONGER_WATCHED})

# One lock for "something is about to become new", so a page read can wait for it.
_NEW_ALERTS_LOCK = func.hashtextextended("alerts-new", 0)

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


def period_count(session: Session, incident: Incident) -> int:
    return (
        session.scalar(select(func.count(Period.id)).where(Period.incident_id == incident.id)) or 0
    )


def wait_for_uncommitted_alerts(session: Session) -> None:
    """Call before taking the instant of a page read.

    ``new_since`` is set before the commit. Waiting here means every alert with an earlier
    ``new_since`` is visible to the page, so "mark all as seen" cannot hide an unseen one.
    Later reports wait until this transaction ends.
    """
    session.execute(select(func.pg_advisory_xact_lock(_NEW_ALERTS_LOCK)))


def _make_new(session: Session, incident: Incident) -> None:
    """Puts the dot back, unless the kind is muted. A failure is never taken as seen."""
    session.execute(select(func.pg_advisory_xact_lock_shared(_NEW_ALERTS_LOCK)))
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
        about=[stored_item(item) for item in signal.about],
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
    # What the owner closed stays closed (a visit is handled by _moved_again).
    if incident.closed_by == OWNER or incident.resolved_at is None:
        return False

    if signal.category in _PER_VISIT:
        return True

    started_at = signal.started_at or signal.observed_at
    window = timedelta(seconds=get_alert_settings().reopen_s)

    return signal.category in _PER_PERIOD and started_at - incident.resolved_at <= window


def _moved_again(incident: Incident, signal: AlertSignal) -> bool:
    """A newer forecast for a visit the owner had closed: still the same alert."""
    return (
        signal.category in _PER_VISIT
        and incident.closed_by == OWNER
        and signal.observed_at > incident.last_observed_at
    )


def _take_newer(incident: Incident, signal: AlertSignal) -> None:
    """A late, older finding never moves the incident back in time."""
    if signal.observed_at < incident.last_observed_at:
        return

    incident.last_observed_at = signal.observed_at
    incident.title = signal.title
    incident.detail = signal.detail
    incident.evidence = unwatched.carried_over(incident, signal.evidence)

    if signal.about:
        incident.about = [stored_item(item) for item in signal.about]


def _is_late(incident: Incident, period: Period, signal: AlertSignal) -> bool:
    """Made before the last thing known about a closed incident, but delivered after it."""
    known_until = [incident.last_observed_at]

    if period.ended_at is not None:
        known_until.append(period.ended_at)

    # The owner closes when it suits them, so that says nothing about the finding.
    if incident.resolved_at is not None and incident.closed_by != OWNER:
        known_until.append(incident.resolved_at)

    return signal.observed_at <= max(known_until)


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

    period = latest_period(session, incident)

    if _is_late(incident, period, signal):
        return incident, False

    if signal.category in _ONCE_PER_PRINT and incident.attempt_id is not None:
        _take_newer(incident, signal)

        return incident, False

    # Closed by the owner while it was going on, and it still is: a short return is no end.
    if signal.category in _PER_PERIOD and incident.closed_by == OWNER and period.ended_at is None:
        _take_newer(incident, signal)

        return incident, False

    if _reopens(incident, signal):
        incident.resolved_at = None
        incident.closed_by = None
        _add_period(session, incident, signal)
        _take_newer(incident, signal)

        return incident, False

    if _moved_again(incident, signal):
        incident.resolved_at = None
        incident.closed_by = None

        # A second period only when it fitted in between; otherwise it never stopped.
        if period.ended_at is None:
            _make_new(session, incident)
        else:
            _add_period(session, incident, signal)

        _take_newer(incident, signal)

        return incident, False

    return _open(session, signal), True
