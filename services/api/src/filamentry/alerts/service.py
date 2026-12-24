"""Public functions of the alerts module. Other modules call these, never the tables.

Alerts calls nobody: it records what is reported and shows it in the local inbox.
"""

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.alerts import grouping, history, mutes, sources, unwatched
from filamentry.alerts.config import get_alert_settings
from filamentry.alerts.contracts import (
    PRINT_END_CATEGORIES,
    AlertCategory,
    AlertSignal,
    OpenAlert,
    PrinterSource,
    ReportedAlert,
    Severity,
    VisitForecast,
)
from filamentry.alerts.models import Finding, FinishReference, Incident, NotedResult
from filamentry.core.clock import utc_now

_RESULT_CATEGORIES = (
    AlertCategory.PRINTER_FAILURE,
    AlertCategory.PRINT_FINISHED,
    AlertCategory.PRINT_ENDED_UNKNOWN,
)


def printer_source() -> PrinterSource:
    """Which printer is on, the same answer the alerts themselves go by."""
    return sources.printer_source()


# Shared by every change to an alert, held alone by a change to all of them.
_ALL_INCIDENTS_LOCK = func.hashtextextended("alerts-all", 0)


def lock_all_incidents(session: Session) -> None:
    """No alert changes elsewhere until the commit. Call it before touching any alert."""
    session.execute(select(func.pg_advisory_xact_lock(_ALL_INCIDENTS_LOCK)))


def _hold_off_changes_to_all(session: Session) -> None:
    session.execute(select(func.pg_advisory_xact_lock_shared(_ALL_INCIDENTS_LOCK)))


def lock_incident_key(session: Session, incident_key: str) -> None:
    """Changes to one problem run one after the other until the commit."""
    _hold_off_changes_to_all(session)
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

    periods = grouping.period_count(session, incident)
    is_reopened = was_closed and incident.resolved_at is None

    if is_new_incident:
        history.alert_opened(session, incident, signal)
    elif is_reopened or periods > periods_before:
        history.alert_is_back(session, incident, signal, period_count=periods)

    return ReportedAlert(incident.id, new_finding=True, new_incident=is_new_incident)


def resolve(
    session: Session, incident_key: str, at: datetime, *, recovered_at: datetime | None = None
) -> None:
    """The problem ended by itself, for example the camera came back. Safe to repeat.

    ``at`` closes the incident; ``recovered_at`` is when the problem was gone, if that was
    earlier. A replayed recovery from before the current period began does not close it.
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
            session.flush()
            history.contact_is_back(session, incident, period)

        return

    if recovered_at is not None:
        period.ended_at = unwatched.end_of(incident, period, recovered_at)
    else:
        period.ended_at = period.ended_at or at

    incident.resolved_at = at
    incident.closed_by = grouping.PROBLEM
    session.flush()
    history.contact_is_back(session, incident, period)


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
    session.flush()


def stop_watching_visits(session: Session, printer_id: UUID, at: datetime) -> None:
    """The printer is no longer watched, so its visits that left their window close too (D7).

    They are kept per visit, not per print, so the caller cannot name them.
    """
    incident_keys = session.scalars(
        select(Incident.incident_key)
        .where(
            Incident.printer_id == printer_id,
            Incident.category == AlertCategory.VISIT_MOVED,
            Incident.resolved_at.is_(None),
        )
        .order_by(Incident.incident_key)
    ).all()

    for incident_key in incident_keys:
        stop_watching(session, incident_key, at, printer_removed=True)


def is_still_there(session: Session, incident_key: str) -> bool:
    """Whether the problem was reported and not seen to end since, also if the owner closed it.

    After the watching stopped nobody knows, so the next time it is seen counts as new.
    """
    incident = grouping.latest_incident(session, incident_key)

    if incident is None or incident.closed_by in grouping.END_UNSEEN:
        return False

    return grouping.latest_period(session, incident).ended_at is None


def recovering(session: Session, incident_key: str, since: datetime | None) -> None:
    """The problem is gone since ``since`` but not for long enough to close; None: it is not.

    A finding made after ``since`` starts a new period of the same incident.
    """
    lock_incident_key(session, incident_key)
    incident = _open_incident(session, incident_key)

    if incident is None or (since is not None and since < incident.started_at):
        return

    period = grouping.latest_period(session, incident)
    period.ended_at = None if since is None else unwatched.end_of(incident, period, since)
    session.flush()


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
    session.flush()


def open_alert(session: Session, incident_key: str) -> OpenAlert | None:
    incident = _open_incident(session, incident_key)

    if incident is None:
        return None

    back_since = grouping.latest_period(session, incident).ended_at

    return OpenAlert(incident.id, incident.evidence, back_since)


def unfinished_alert(session: Session, incident_key: str) -> OpenAlert | None:
    """Like ``open_alert``, and also one the owner closed while the problem was still there."""
    current = open_alert(session, incident_key)

    if current is not None or not is_still_there(session, incident_key):
        return current

    incident = grouping.latest_incident(session, incident_key)

    return None if incident is None else OpenAlert(incident.id, incident.evidence, back_since=None)


def note_look(
    session: Session,
    printer_id: UUID,
    *,
    recorded_at: datetime | None,
    next_look_after_s: float,
) -> datetime | None:
    """Tells that a printer was looked at. Returns when this look was planned; None for the first.

    ``recorded_at`` is how far a recording was read, None for a printer on the real clock. The
    answer is on the server's clock.
    """
    return sources.note_look(
        session, printer_id, recorded_at=recorded_at, next_look_after_s=next_look_after_s
    )


def answer_running_prints_with(is_running: Callable[[Session, UUID], bool]) -> None:
    """The printer module knows which prints run. It gives its answer here once, at the start, so
    this module needs no import of it."""
    mutes.answer_running_prints_with(is_running)


def finish_reference(session: Session, attempt_id: UUID) -> datetime | None:
    """The finish a new one of this print is compared with; None before the first."""
    reference = session.get(FinishReference, attempt_id)

    return None if reference is None else reference.finish_at


def keep_finish_reference(session: Session, attempt_id: UUID, finish_at: datetime) -> None:
    reference = session.get(FinishReference, attempt_id)

    if reference is None:
        session.add(FinishReference(attempt_id=attempt_id, finish_at=finish_at))
    else:
        reference.finish_at = finish_at

    session.flush()


def _is_same_forecast(evidence: dict[str, Any], forecast: VisitForecast) -> bool:
    """The same window, and needed at about the time the alert already shows."""
    window = (forecast.window_start_at.isoformat(), forecast.window_end_at.isoformat())

    if (evidence["window_start_at"], evidence["window_end_at"]) != window:
        return False

    moved = abs(forecast.needed_at - datetime.fromisoformat(evidence["needed_at"]))

    return moved < timedelta(seconds=get_alert_settings().visit_moved_s)


def report_visit(session: Session, forecast: VisitForecast) -> None:
    """Raises when the next needed visit moves out of its window; closes when it fits again."""
    incident_key = f"visit:{forecast.visit_key}"
    lock_incident_key(session, incident_key)
    latest = grouping.latest_incident(session, incident_key)

    # Delivered late: a newer forecast has already been judged.
    if latest is not None and forecast.observed_at < latest.last_observed_at:
        return

    if forecast.window_start_at <= forecast.needed_at <= forecast.window_end_at:
        resolve(session, incident_key, forecast.observed_at)
        return

    # About the same forecast again adds nothing, also after the owner closed its alert.
    if (
        latest is not None
        and _is_same_forecast(latest.evidence, forecast)
        and is_still_there(session, incident_key)
    ):
        latest.last_observed_at = forecast.observed_at
        session.flush()
        return

    needed_at = forecast.needed_at.isoformat()
    evidence = {
        "needed_at": needed_at,
        "window_start_at": forecast.window_start_at.isoformat(),
        "window_end_at": forecast.window_end_at.isoformat(),
    }

    report(
        session,
        AlertSignal(
            finding_key=f"{incident_key}:{forecast.observed_at.isoformat()}:{needed_at}",
            incident_key=incident_key,
            category=AlertCategory.VISIT_MOVED,
            severity=Severity.WARNING,
            title="A visit no longer fits its planned time",
            detail="The next time you are needed falls outside the planned window.",
            observed_at=forecast.observed_at,
            printer_id=forecast.printer_id,
            attempt_id=forecast.attempt_id,
            simulated=forecast.simulated,
            evidence=evidence,
        ),
    )


def _end_alerts_without_result(session: Session, attempt_id: UUID) -> list[Incident]:
    return list(
        session.scalars(
            select(Incident).where(
                Incident.attempt_id == attempt_id,
                Incident.category.in_(_RESULT_CATEGORIES),
                Incident.result_noted_at.is_(None),
            )
        )
    )


def values_changed_by_result(session: Session, attempt_id: UUID) -> tuple[str, ...]:
    """What ``handle_print_result`` is going to change, so ask before calling it.

    It writes no entry itself. The entry about the result lists these in ``ends_undo``, or an older
    "Marked the alert as new" or "Muted" would still offer an undo.
    """
    new_alerts = [
        incident
        for incident in _end_alerts_without_result(session, attempt_id)
        if incident.handled_at is None
    ]
    kinds = mutes.kinds_muted_until_end_of(session, attempt_id)

    return (
        *(history.seen_value(incident.id) for incident in new_alerts),
        *(history.muted_value(kind) for kind in kinds),
    )


def handle_print_result(session: Session, actor: Actor, attempt_id: UUID) -> None:
    """The owner noted how a print ended: its end alerts are handled. Camera alerts stay.

    A mute that waited for the end of this print ends too: the printer may never report it.
    The entry about that result says it all, so the alerts add none (``values_changed_by_result``).
    """
    _hold_off_changes_to_all(session)
    noted_at = utc_now()
    session.execute(
        insert(NotedResult)
        .values(attempt_id=attempt_id, noted_at=noted_at)
        .on_conflict_do_nothing()
    )
    mutes.end_print_mutes(session, attempt_id)

    for incident in _end_alerts_without_result(session, attempt_id):
        incident.result_noted_at = noted_at

        incident.handled_at = incident.handled_at or noted_at
