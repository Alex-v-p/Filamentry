"""What the owner should hear about. Every key names the problem, so a replay adds nothing."""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity
from filamentry.core.signals import SignalState
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import (
    AttemptState,
    PrinterObservation,
    PrinterStatus,
    RaisedFinding,
)
from filamentry.printer.models import Attempt, Job, Printer

TELEMETRY = "telemetry"
CAMERA = "camera"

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


def track_outage(
    session: Session,
    printer: Printer,
    stream: str,
    *,
    good: bool,
    at: datetime,
    settings: PrinterSettings,
) -> None:
    """Opens after the unavailable threshold, closes after a period of good data."""
    good_at_field = f"{stream}_good_at"
    since_field = f"{stream}_good_since"
    open_field = f"{stream}_outage_open"
    key = outage_key(stream, printer.id)

    if good:
        since = getattr(printer, since_field) or at
        setattr(printer, since_field, since)
        setattr(printer, good_at_field, at)

        if getattr(printer, open_field) and at - since >= timedelta(seconds=settings.recovery_s):
            alerts.resolve(session, key, at)
            setattr(printer, open_field, False)

        return

    setattr(printer, since_field, None)
    limit_s = (
        settings.telemetry_unavailable_s if stream == TELEMETRY else settings.camera_unavailable_s
    )
    last_good = getattr(printer, good_at_field) or printer.watch_started_at or at

    if getattr(printer, open_field) or at - last_good <= timedelta(seconds=limit_s):
        return

    category, title, detail = _OUTAGES[stream]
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
            printer_id=printer.id,
            simulated=printer.simulated,
        ),
    )
    setattr(printer, open_field, True)


def close_outages(session: Session, printer: Printer, at: datetime) -> None:
    """The owner stopped monitoring: a missing signal is no longer a problem."""
    for stream in (TELEMETRY, CAMERA):
        alerts.resolve(session, outage_key(stream, printer.id), at)
        setattr(printer, f"{stream}_outage_open", False)
        setattr(printer, f"{stream}_good_since", None)
        setattr(printer, f"{stream}_good_at", None)

    printer.watch_started_at = None


def attempt_ended(session: Session, attempt: Attempt, at: datetime) -> None:
    """A failure or completion the printer itself reported."""
    if attempt.state == AttemptState.FAILED:
        category = AlertCategory.PRINTER_FAILURE
        severity = Severity.CRITICAL
        title = "The printer reported a failed print"
        key = f"printer_failure:{attempt.id}"
    elif attempt.state == AttemptState.SUCCEEDED:
        category = AlertCategory.PRINT_FINISHED
        severity = Severity.INFO
        title = "Print finished"
        key = f"print_finished:{attempt.id}"
    else:
        return

    alerts.report(
        session,
        AlertSignal(
            finding_key=key,
            incident_key=key,
            category=category,
            severity=severity,
            title=title,
            detail=f"{attempt.label or 'An unnamed job'}: confirm the filament it used.",
            observed_at=at,
            printer_id=attempt.printer_id,
            attempt_id=attempt.id,
            simulated=attempt.simulated,
        ),
    )


def _running_values(signals: dict[str, Any], name: str) -> tuple[Any, datetime] | None:
    """A value from the previous observation, only when that one still carried it."""
    entry = signals.get(name)

    if entry is None or entry["reported"] != SignalState.FRESH:
        return None

    return entry["value"], datetime.fromisoformat(entry["observed_at"])


def check_readings(
    session: Session,
    printer: Printer,
    previous: dict[str, Any],
    observation: PrinterObservation,
    attempt: Attempt,
    settings: PrinterSettings,
) -> None:
    """Compares two successive observations of the same running job."""
    status = _running_values(previous, "status")

    if status is None or status[0] != PrinterStatus.PRINTING:
        return

    if observation.status.value != PrinterStatus.PRINTING:
        return

    before = _running_values(previous, "nozzle")
    nozzle = observation.nozzle_c.value

    if before is not None and nozzle is not None:
        drop = before[0] - nozzle

        if drop >= settings.temperature_drop_c:
            _report_reading(
                session,
                attempt,
                observation,
                AlertCategory.TEMPERATURE,
                "Nozzle temperature dropped",
                f"Nozzle {nozzle:g} °C, down {drop:g} °C since the previous reading.",
            )

    before = _running_values(previous, "remaining")
    remaining_s = observation.remaining_s.value

    if before is not None and remaining_s is not None:
        previous_finish = before[1] + timedelta(seconds=before[0])
        finish = observation.observed_at + timedelta(seconds=remaining_s)
        shift_s = (finish - previous_finish).total_seconds()

        if shift_s >= settings.finish_shift_s:
            _report_reading(
                session,
                attempt,
                observation,
                AlertCategory.FINISH_SHIFTED,
                "The expected finish moved later",
                f"The printer now expects to finish {round(shift_s / 60)} minutes later.",
            )


def _report_reading(
    session: Session,
    attempt: Attempt,
    observation: PrinterObservation,
    category: AlertCategory,
    title: str,
    detail: str,
) -> None:
    key = f"{category}:{attempt.id}"
    alerts.report(
        session,
        AlertSignal(
            finding_key=f"{key}:{observation.observation_key}",
            incident_key=key,
            category=category,
            severity=Severity.WARNING,
            title=title,
            detail=detail,
            observed_at=observation.observed_at,
            printer_id=attempt.printer_id,
            attempt_id=attempt.id,
            simulated=attempt.simulated,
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
            ),
        )
