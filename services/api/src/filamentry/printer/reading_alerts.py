"""Alerts from the readings of a running print: a pause, the nozzle and the expected finish.

A reading is only compared with one of the same print. The nozzle is compared with the reading
right before it, so never across a gap; the finish with a reference that is kept for the print.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal, Severity
from filamentry.core.signals import SignalState
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import PrinterObservation, PrinterStatus
from filamentry.printer.models import Attempt, Printer

# How near its earlier value the nozzle has to come back before a temperature alert can close.
_TEMPERATURE_BACK_WITHIN_C = 10


def _report_reading(
    session: Session,
    attempt: Attempt,
    observation: PrinterObservation,
    category: AlertCategory,
    title: str,
    detail: str,
    evidence: dict[str, Any],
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
            evidence=evidence,
        ),
    )


def _follows_directly(
    printer: Printer,
    previous: dict[str, Any],
    observation: PrinterObservation,
    attempt: Attempt,
    settings: PrinterSettings,
) -> bool:
    """Whether the previous status is of this same print, with no gap in between."""
    status = previous.get("status")

    if status is None or status["reported"] != SignalState.FRESH:
        return False

    # Watching starts with this look, or the looks before it failed.
    if printer.watch_started_at is None or printer.consecutive_failures:
        return False

    previous_at = datetime.fromisoformat(status["observed_at"])

    if attempt.started_at is None or previous_at < attempt.started_at:
        return False

    # The recording has minutes between two steps, and nothing is missing in between.
    if printer.simulated:
        return True

    age = observation.observed_at - previous_at

    return age <= timedelta(seconds=settings.telemetry_stale_s)


def _previous_nozzle(previous: dict[str, Any]) -> float | None:
    """The nozzle at the previous status, only when the printer was printing and gave it."""
    nozzle = previous.get("nozzle")

    if previous["status"]["value"] != PrinterStatus.PRINTING:
        return None

    if nozzle is None or nozzle["reported"] != SignalState.FRESH:
        return None

    return float(nozzle["value"])


def _check_pause(session: Session, attempt: Attempt, observation: PrinterObservation) -> None:
    """A paused printer waits for the owner until it prints again."""
    status = observation.status.value
    key = f"{AlertCategory.NEEDS_ATTENTION}:{attempt.id}"

    if status == PrinterStatus.PRINTING:
        alerts.resolve(session, key, observation.observed_at)
    elif status == PrinterStatus.PAUSED and not alerts.is_still_there(session, key):
        _report_reading(
            session,
            attempt,
            observation,
            AlertCategory.NEEDS_ATTENTION,
            "The printer is paused",
            "The printer reported that it is paused.",
            {},
        )


def _check_temperature_back(
    session: Session,
    attempt: Attempt,
    observation: PrinterObservation,
    settings: PrinterSettings,
    *,
    follows_directly: bool,
) -> None:
    """Closes a temperature alert once the nozzle stayed near its earlier value."""
    key = f"{AlertCategory.TEMPERATURE}:{attempt.id}"
    current = alerts.unfinished_alert(session, key)
    nozzle = observation.nozzle_c.value

    if current is None or nozzle is None:
        return

    if current.evidence["before_c"] - nozzle > _TEMPERATURE_BACK_WITHIN_C:
        alerts.recovering(session, key, None)
        return

    # The owner closed it already: that it is over only tells the next drop apart from this one.
    if alerts.open_alert(session, key) is None:
        alerts.resolve(session, key, observation.observed_at)
        return

    # Nobody saw whether it stayed near its value during a gap, so the wait begins again.
    back_since = current.back_since if follows_directly else None
    since = back_since or observation.observed_at

    if observation.observed_at - since >= timedelta(seconds=settings.recovery_s):
        alerts.resolve(session, key, observation.observed_at, recovered_at=since)
    else:
        alerts.recovering(session, key, since)


def _check_temperature(
    session: Session,
    previous: dict[str, Any],
    observation: PrinterObservation,
    attempt: Attempt,
    settings: PrinterSettings,
    *,
    follows_directly: bool,
) -> None:
    before_c = _previous_nozzle(previous) if follows_directly else None
    nozzle = observation.nozzle_c.value

    if before_c is None or nozzle is None or before_c - nozzle < settings.temperature_drop_c:
        _check_temperature_back(
            session, attempt, observation, settings, follows_directly=follows_directly
        )
        return

    drop = before_c - nozzle

    # A further drop keeps the value from before the first one, or a partial recovery would pass
    # for a full one.
    current = alerts.unfinished_alert(session, f"{AlertCategory.TEMPERATURE}:{attempt.id}")

    if current is not None:
        before_c = current.evidence["before_c"]

    _report_reading(
        session,
        attempt,
        observation,
        AlertCategory.TEMPERATURE,
        "Nozzle temperature dropped",
        f"Nozzle {nozzle:g} °C, down {drop:g} °C since the previous reading.",
        {"nozzle_c": nozzle, "before_c": before_c},
    )


def _check_finish(
    session: Session,
    observation: PrinterObservation,
    attempt: Attempt,
    settings: PrinterSettings,
) -> None:
    """Compares the finish with a kept reference, so one that creeps in small steps shows too.

    The reference is the first finish of this print, and after an alert the finish it shows.
    """
    remaining_s = observation.remaining_s.value

    if remaining_s is None:
        return

    finish_at = observation.observed_at + timedelta(seconds=remaining_s)
    reference_at = alerts.finish_reference(session, attempt.id)

    if reference_at is None:
        alerts.keep_finish_reference(session, attempt.id, finish_at)
        return

    shift_s = (finish_at - reference_at).total_seconds()

    if abs(shift_s) < settings.finish_shift_s:
        return

    direction = "later" if shift_s > 0 else "earlier"
    minutes = round(abs(shift_s) / 60)
    _report_reading(
        session,
        attempt,
        observation,
        AlertCategory.FINISH_SHIFTED,
        f"The expected finish moved {direction}",
        f"The printer now expects to finish {minutes} minutes {direction}.",
        {
            "shift_s": round(shift_s),
            "finish_at": finish_at.isoformat(),
            "reference_at": reference_at.isoformat(),
        },
    )
    alerts.keep_finish_reference(session, attempt.id, finish_at)


def check_readings(
    session: Session,
    printer: Printer,
    previous: dict[str, Any],
    observation: PrinterObservation,
    attempt: Attempt,
    settings: PrinterSettings,
) -> None:
    """Checks a new status of the running print. ``previous`` holds the signals before it."""
    _check_pause(session, attempt, observation)

    if observation.status.value != PrinterStatus.PRINTING:
        return

    follows_directly = _follows_directly(printer, previous, observation, attempt, settings)
    _check_temperature(
        session, previous, observation, attempt, settings, follows_directly=follows_directly
    )
    _check_finish(session, observation, attempt, settings)
