"""Recording what is reported: findings, an end, a time in which nobody watched.

Every change of one problem holds the lock of its key, and stores the title and text again.
"""

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.alerts import grouping, history, mutes, pictures, telling, unwatched
from filamentry.alerts.contracts import (
    PRINT_END_CATEGORIES,
    AlertSignal,
    OpenAlert,
    ReportedAlert,
)
from filamentry.alerts.models import Finding, Incident

lock_all_incidents = grouping.lock_all_incidents
hold_off_changes_to_all = grouping.hold_off_changes_to_all


def lock_incident_key(session: Session, incident_key: str) -> None:
    """Changes to one problem run one after the other until the commit."""
    hold_off_changes_to_all(session)
    session.execute(
        select(func.pg_advisory_xact_lock(func.hashtextextended(f"alerts:{incident_key}", 0)))
    )


def _open_incident(session: Session, incident_key: str) -> Incident | None:
    return session.scalars(
        select(Incident).where(
            Incident.incident_key == incident_key, Incident.resolved_at.is_(None)
        )
    ).one_or_none()


def report(session: Session, signal: AlertSignal) -> ReportedAlert:
    """Records a finding once and groups it into an incident (see ``grouping``).

    A finding that was reported before changes nothing, also when its incident is closed by now.
    """
    lock_incident_key(session, signal.incident_key)
    known_incident_id = session.scalars(
        select(Finding.incident_id).where(Finding.finding_key == signal.finding_key)
    ).one_or_none()

    if known_incident_id is not None:
        return ReportedAlert(known_incident_id, new_finding=False, new_incident=False)

    # Before placing it: a failure of the print a mute waited for must show.
    if signal.category in PRINT_END_CATEGORIES and signal.attempt_id is not None:
        mutes.end_print_mutes(session, signal.attempt_id)

    latest = grouping.latest_incident(session, signal.incident_key)
    was_closed = latest is not None and latest.resolved_at is not None
    periods_before = 0 if latest is None else grouping.period_count(session, latest)
    incident, is_new_incident = grouping.place(session, signal)
    is_dismissed = incident.answer == grouping.DISMISSED
    finding = Finding(
        finding_key=signal.finding_key,
        incident_id=incident.id,
        detail=signal.detail,
        observed_at=signal.observed_at,
        evidence={**signal.evidence, telling.WHILE_DISMISSED: True}
        if is_dismissed
        else signal.evidence,
    )
    session.add(finding)
    session.flush()

    if signal.picture is not None:
        pictures.keep(session, incident, signal.picture, finding=finding)

    telling.retell(session, incident)

    periods = grouping.period_count(session, incident)
    is_reopened = was_closed and incident.resolved_at is None

    if is_new_incident:
        history.alert_opened(session, incident, signal)
    elif is_reopened or periods > periods_before:
        history.alert_is_back(session, incident, signal, period_count=periods)

    return ReportedAlert(incident.id, new_finding=True, new_incident=is_new_incident)


def _add_facts(incident: Incident, facts: Mapping[str, Any] | None) -> None:
    if facts:
        # A new dict, because a change inside the stored one is not noticed.
        incident.evidence = {**incident.evidence, **facts}


def resolve(
    session: Session,
    incident_key: str,
    at: datetime,
    *,
    recovered_at: datetime | None = None,
    facts: Mapping[str, Any] | None = None,
) -> None:
    """The problem ended by itself, for example the camera came back. Safe to repeat.

    ``at`` closes the incident; ``recovered_at`` is when the problem was gone, if that was
    earlier. A replayed recovery from before the current period began does not close it. ``facts``
    are what the text of the alert says about the end (``words.py``).
    """
    lock_incident_key(session, incident_key)
    incident = grouping.latest_incident(session, incident_key)

    if incident is None or incident.started_at > at:
        return

    period = grouping.latest_period(session, incident)

    if incident.resolved_at is not None:
        # The owner closed it while it was still there. That it has ended now is kept, so the
        # next occurrence is told apart from this one.
        if incident.closed_by == grouping.OWNER and period.ended_at is None:
            period.ended_at = recovered_at or at
            _add_facts(incident, facts)
            telling.retell(session, incident)
            history.contact_is_back(session, incident, period)

        return

    if recovered_at is not None:
        period.ended_at = unwatched.end_of(incident, period, recovered_at)
    else:
        period.ended_at = period.ended_at or at

    incident.resolved_at = at
    incident.closed_by = grouping.PROBLEM
    _add_facts(incident, facts)
    telling.retell(session, incident)
    history.contact_is_back(session, incident, period)


def note_facts(session: Session, incident_key: str, facts: Mapping[str, Any]) -> None:
    """Something beside the problem changed, which the text of the open alert says. No news: the
    dot and the periods stay."""
    lock_incident_key(session, incident_key)
    incident = _open_incident(session, incident_key)

    if incident is None:
        return

    if all(name in incident.evidence and incident.evidence[name] == facts[name] for name in facts):
        return

    _add_facts(incident, facts)
    telling.retell(session, incident)


def stop_watching(
    session: Session, incident_key: str, at: datetime, *, printer_removed: bool = False
) -> None:
    """Nobody is looking any more: the alert closes, but the problem was not seen to end.

    It follows from pausing the monitoring, which is the one entry in the history, or, with
    ``printer_removed``, from an own printer that is no longer watched, which has no entry.
    """
    lock_incident_key(session, incident_key)
    incident = _open_incident(session, incident_key)

    if incident is None:
        return

    # A recovery that had already begun stays as the period's end; otherwise it stays empty.
    incident.resolved_at = at
    incident.closed_by = (
        grouping.NO_LONGER_WATCHED if printer_removed else grouping.MONITORING_PAUSED
    )
    incident.not_watched_from = at
    telling.retell(session, incident)


def is_still_there(session: Session, incident_key: str) -> bool:
    """Whether the problem was reported and not seen to end since, also if the owner closed it.

    After the watching stopped nobody knows, so the next time it is seen counts as new.
    """
    incident = grouping.latest_incident(session, incident_key)

    if incident is None or incident.closed_by in grouping.END_UNSEEN:
        return False

    return grouping.latest_period(session, incident).ended_at is None


def recovering(
    session: Session,
    incident_key: str,
    since: datetime | None,
    *,
    facts: Mapping[str, Any] | None = None,
) -> None:
    """The problem is gone since ``since`` but not for long enough to close; None: it is not.

    A finding made after ``since`` starts a new period of the same incident.
    """
    lock_incident_key(session, incident_key)
    incident = _open_incident(session, incident_key)

    if incident is None or (since is not None and since < incident.started_at):
        return

    period = grouping.latest_period(session, incident)
    period.ended_at = None if since is None else unwatched.end_of(incident, period, since)
    _add_facts(incident, facts)
    telling.retell(session, incident)


def was_not_watched(
    session: Session, incident_key: str, *, since: datetime, until: datetime
) -> None:
    """Filamentry was off in this time, while the problem was not known to be over.

    ``until`` is the first look after it. The time is no part of the problem's duration.
    """
    lock_incident_key(session, incident_key)
    incident = grouping.latest_incident(session, incident_key)

    if incident is None:
        return

    if incident.resolved_at is not None and not is_still_there(session, incident_key):
        return

    unwatched.add(incident, since, until)
    telling.retell(session, incident)


def open_alert(session: Session, incident_key: str) -> OpenAlert | None:
    incident = _open_incident(session, incident_key)

    if incident is None:
        return None

    back_since = grouping.latest_period(session, incident).ended_at

    return OpenAlert(incident.id, incident.evidence, back_since, incident.started_at)


def unfinished_alert(session: Session, incident_key: str) -> OpenAlert | None:
    """Like ``open_alert``, and also one the owner closed while the problem was still there."""
    current = open_alert(session, incident_key)

    if current is not None or not is_still_there(session, incident_key):
        return current

    incident = grouping.latest_incident(session, incident_key)

    if incident is None:
        return None

    return OpenAlert(incident.id, incident.evidence, None, incident.started_at)
