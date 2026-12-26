"""What the owner should hear about. Every key names the problem, so a replay adds nothing.

Outages, how a print ended and ready-made findings are here; what the readings of a running print
say is in ``reading_alerts``.
"""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity
from filamentry.core.clock import utc_now
from filamentry.core.signals import CLOCK_TOLERANCE_S
from filamentry.printer import signals as printer_signals
from filamentry.printer import stretches
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import (
    AttemptState,
    Capability,
    CapabilitySupport,
    RaisedFinding,
)
from filamentry.printer.history_subject import print_and_models
from filamentry.printer.models import Attempt, Job, Printer
from filamentry.printer.reading_alerts import check_readings as check_readings

TELEMETRY = "telemetry"
CAMERA = "camera"

CLOCK_WENT_BACK = (
    "The server's clock went back. New status is ignored until it is later than the last one."
)

_WHILE_RUNNING = (
    AlertCategory.NEEDS_ATTENTION,
    AlertCategory.TEMPERATURE,
    AlertCategory.FINISH_SHIFTED,
)

_OUTAGES = {
    TELEMETRY: (
        AlertCategory.TELEMETRY_INTERRUPTED,
        "Printer status interrupted",
        "No fresh status from the printer. This does not mean the print stopped.",
    ),
    CAMERA: (
        AlertCategory.CAMERA_INTERRUPTED,
        "Camera interrupted",
        "No fresh camera picture. This does not mean the print stopped.",
    ),
}


def outage_key(stream: str, printer_id: UUID) -> str:
    return f"{stream}:{printer_id}"


def _next_look_after_s(printer: Printer, settings: PrinterSettings) -> float:
    """How long the loop waits before it looks at this printer again."""
    now = utc_now()
    waits_s = [_wait_s(printer.retry_after, now)]

    if printer.capabilities.get(Capability.CAMERA) != CapabilitySupport.UNSUPPORTED:
        waits_s.append(_wait_s(printer.camera_retry_after, now))

    return max(settings.poll_s, min(waits_s))


def _wait_s(until: datetime | None, now: datetime) -> float:
    return 0 if until is None else max((until - now).total_seconds(), 0)


def _start_after_unwatched_time(
    session: Session, printer: Printer, at: datetime, settings: PrinterSettings
) -> None:
    """Time in which Filamentry itself did not look is unknown, never part of an outage.

    When this look comes later than planned, both streams count from it, as if watching begins
    now. The margin is room for a slow round. After a good look the wait and the margin together
    are shorter than any outage limit, so what slips through never opens an outage by itself.
    """
    planned_at = alerts.note_look(
        session,
        printer.id,
        recorded_at=None,
        next_look_after_s=_next_look_after_s(printer, settings),
    )
    margin = timedelta(seconds=settings.telemetry_stale_s)

    if planned_at is None or utc_now() <= planned_at + margin:
        return

    not_watched_since = at - (utc_now() - planned_at)

    # Else the owner had paused the watching, and it began again only now.
    if printer.watch_started_at is not None and printer.watch_started_at < not_watched_since:
        for stream in (TELEMETRY, CAMERA):
            alerts.was_not_watched(
                session, outage_key(stream, printer.id), since=not_watched_since, until=at
            )

        stretches.was_not_watched(session, printer, not_watched_since, at)

    _forget_good_readings(printer)
    printer.watch_started_at = at


def _tell_when_the_clock_went_back(printer: Printer) -> None:
    """A status older than the last one is ignored, so nothing new shows until the clock is past
    that one again. Without a word the printer would only look out of reach."""
    ahead = timedelta(seconds=CLOCK_TOLERANCE_S)

    if (
        printer.last_observed_at is not None
        and printer.last_observed_at > printer_signals.printer_now(printer) + ahead
    ):
        printer.diagnostics = [*printer.diagnostics, CLOCK_WENT_BACK]


def _follow_recording(
    session: Session, printer: Printer, at: datetime, settings: PrinterSettings
) -> None:
    """A recording waits for its next step, so nothing in it goes unwatched."""
    alerts.note_look(
        session,
        printer.id,
        recorded_at=at,
        next_look_after_s=_next_look_after_s(printer, settings),
    )

    # Watching may have begun before the first step was read, by a clock that ran ahead of it.
    if printer.watch_started_at is not None and printer.watch_started_at > at:
        printer.watch_started_at = at


def note_look(
    session: Session,
    printer: Printer,
    at: datetime,
    settings: PrinterSettings,
    *,
    is_answered: bool,
) -> None:
    """Call it for every look, before its readings are judged. A repeated answer is a look too."""
    if not printer.has_recording_clock:
        _start_after_unwatched_time(session, printer, at, settings)

        if is_answered:
            _tell_when_the_clock_went_back(printer)
    elif is_answered and printer.clock_at is not None:
        _follow_recording(session, printer, printer.clock_at, settings)


def _forget_good_readings(printer: Printer) -> None:
    for stream in (TELEMETRY, CAMERA):
        setattr(printer, f"{stream}_good_since", None)
        setattr(printer, f"{stream}_good_at", None)


def track_outage(
    session: Session,
    printer: Printer,
    stream: str,
    *,
    good: bool,
    at: datetime,
    settings: PrinterSettings,
    printer_answered: bool = False,
) -> None:
    """Opens after the unavailable threshold, closes after a period of good data.

    All instants are those of the observations, so a replay gives the same alerts. Call
    ``note_look`` first. ``printer_answered``: for the camera, whether the same look got a status.
    """
    # A recording that can't be read stands still: that says nothing about the printer in it.
    if printer.has_recording_clock and at != printer.clock_at:
        return

    good_at_field = f"{stream}_good_at"
    since_field = f"{stream}_good_since"
    open_field = f"{stream}_outage_open"
    key = outage_key(stream, printer.id)

    if good:
        since = getattr(printer, since_field) or at
        setattr(printer, since_field, since)
        setattr(printer, good_at_field, at)

        if not getattr(printer, open_field):
            return

        if at - since >= timedelta(seconds=settings.recovery_s):
            alerts.resolve(session, key, at, recovered_at=since)
            setattr(printer, open_field, False)
        else:
            alerts.recovering(session, key, since)

        return

    setattr(printer, since_field, None)
    limit_s = (
        settings.telemetry_unavailable_s if stream == TELEMETRY else settings.camera_unavailable_s
    )

    # Lost again before the alert closed: the shorter wait that closing needs applies.
    if getattr(printer, open_field):
        limit_s = settings.recovery_s

    last_good = getattr(printer, good_at_field) or printer.watch_started_at or at

    if at - last_good <= timedelta(seconds=limit_s):
        return

    category, title, detail = _OUTAGES[stream]
    # The key names the last good reading, so one gap is reported once.
    alerts.report(
        session,
        AlertSignal(
            finding_key=f"{key}:{last_good.isoformat()}",
            incident_key=key,
            category=category,
            severity=Severity.WARNING,
            title=title,
            detail=detail,
            observed_at=at,
            started_at=last_good,
            printer_id=printer.id,
            simulated=printer.simulated,
            printer_answered=printer_answered,
        ),
    )
    setattr(printer, open_field, True)


def close_outages(
    session: Session, printer: Printer, at: datetime, *, printer_removed: bool = False
) -> None:
    """Monitoring stopped, by a pause or because the printer left the settings.

    Nobody sees any more whether a problem goes on. That holds for a pause and a temperature of
    the running print too. A moved finish stays during a pause: it says what the printer expected,
    which is still the last thing known. With ``printer_removed``, for an own printer that is no
    longer watched, it closes as well (D7).
    """
    for stream in (TELEMETRY, CAMERA):
        key = outage_key(stream, printer.id)
        alerts.stop_watching(session, key, at, printer_removed=printer_removed)

        # An outage the owner closed while it went on still has to be seen to end.
        setattr(printer, f"{stream}_outage_open", alerts.is_still_there(session, key))

    _forget_good_readings(printer)
    printer.watch_started_at = None
    stretches.stop_watching(session, printer, at)

    running = session.scalars(
        select(Attempt.id).where(
            Attempt.printer_id == printer.id,
            Attempt.observed_job_id.is_not(None),
            Attempt.state == AttemptState.RUNNING,
            Attempt.merged_into_id.is_(None),
        )
    )

    categories = [AlertCategory.NEEDS_ATTENTION, AlertCategory.TEMPERATURE]

    if printer_removed:
        categories.append(AlertCategory.FINISH_SHIFTED)
        alerts.stop_watching_visits(session, printer.id, at)

    for attempt_id in running:
        for category in categories:
            key = f"{category}:{attempt_id}"
            alerts.stop_watching(session, key, at, printer_removed=printer_removed)


_ENDINGS = {
    AttemptState.FAILED: (
        AlertCategory.PRINTER_FAILURE,
        Severity.CRITICAL,
        "The printer reported a failed print",
        "confirm the filament it used.",
    ),
    AttemptState.SUCCEEDED: (
        AlertCategory.PRINT_FINISHED,
        Severity.INFO,
        "Print finished",
        "confirm the filament it used.",
    ),
    AttemptState.ENDED_UNKNOWN: (
        AlertCategory.PRINT_ENDED_UNKNOWN,
        Severity.INFO,
        "Print ended, result unknown",
        "say how it went.",
    ),
    AttemptState.CANCELLED: (
        AlertCategory.PRINT_CANCELLED,
        Severity.INFO,
        "Print cancelled",
        "enter the filament it used.",
    ),
}


def _close_while_running(session: Session, attempt: Attempt, at: datetime) -> None:
    for category in _WHILE_RUNNING:
        alerts.resolve(session, f"{category}:{attempt.id}", at)


def _is_running(session: Session, attempt_id: UUID) -> bool:
    attempt = session.get(Attempt, attempt_id)

    return (
        attempt is not None
        and attempt.state == AttemptState.RUNNING
        and attempt.merged_into_id is None
    )


alerts.answer_running_prints_with(_is_running)


def print_result_noted(session: Session, actor: Actor, attempt: Attempt) -> tuple[str, ...]:
    """The owner said how a print ended, possibly one the app still took to be running.

    Safe to repeat. Closes on the printer's clock, like everything the readings raised. Returns the
    values of the alerts that this changed, for the ``ends_undo`` of the entry about the result.
    """
    changed_values = alerts.values_changed_by_result(session, attempt.id)
    printer = session.get(Printer, attempt.printer_id) if attempt.printer_id else None
    at = utc_now() if printer is None else printer_signals.printer_now(printer)

    _close_while_running(session, attempt, at)
    alerts.handle_print_result(session, actor, attempt.id)

    return changed_values


def attempt_ended(session: Session, attempt: Attempt, at: datetime) -> None:
    """One alert for how the print ended. What only mattered while it ran closes."""
    _close_while_running(session, attempt, at)

    ending = _ENDINGS.get(AttemptState(attempt.state))

    if ending is None:
        return

    category, severity, title, request = ending
    key = f"{category}:{attempt.id}"
    alerts.report(
        session,
        AlertSignal(
            finding_key=key,
            incident_key=key,
            category=category,
            severity=severity,
            title=title,
            detail=f"{attempt.label or 'An unnamed job'}: {request}",
            observed_at=at,
            printer_id=attempt.printer_id,
            attempt_id=attempt.id,
            simulated=attempt.simulated,
            evidence={"label": attempt.label},
            about=print_and_models(session, attempt),
        ),
    )


def _attempt_of_job(session: Session, printer_id: UUID, external_id: str | None) -> Attempt | None:
    if external_id is None:
        return None

    return session.scalars(
        select(Attempt)
        .join(Job, Job.id == Attempt.observed_job_id)
        .where(Job.printer_id == printer_id, Job.external_id == external_id)
        .order_by(Job.occurrence.desc())
        .limit(1)
    ).first()


def report_raised(session: Session, printer: Printer, findings: tuple[RaisedFinding, ...]) -> None:
    """Findings that arrive ready-made are labelled scripted: the app detected nothing."""
    for finding in findings:
        attempt = _attempt_of_job(session, printer.id, finding.job_external_id)
        subject = attempt.id if attempt else printer.id
        alerts.report(
            session,
            AlertSignal(
                finding_key=f"scripted:{printer.id}:{finding.event_key}",
                incident_key=f"visual:{subject}:{finding.incident_name}",
                category=AlertCategory.VISUAL_FAILURE,
                severity=Severity.WARNING,
                title="Possible problem seen (scripted example)",
                detail=f"{finding.detail} Scripted example, not a detection.",
                observed_at=finding.observed_at,
                printer_id=printer.id,
                attempt_id=attempt.id if attempt else None,
                evidence={"scripted": True, "score": finding.score},
                simulated=True,
                problem=finding.problem,
                about=print_and_models(session, attempt) if attempt else (),
            ),
        )
