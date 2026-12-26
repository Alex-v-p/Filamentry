"""Alerts from the readings of a running print: a pause, the nozzle and the expected finish.

A reading is only compared with one of the same print. The nozzle is compared with the highest
reading of the minute before it, never across a longer gap or a pause; the finish with a reference
that is kept for the print.
"""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal, OpenAlert, Severity
from filamentry.printer import stretches
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import PrinterObservation, PrinterStatus
from filamentry.printer.history_subject import print_and_models
from filamentry.printer.models import Attempt, Observation, Printer

# How far back the nozzle's highest reading counts (D7, "A sudden temperature change").
_TEMPERATURE_WINDOW = timedelta(seconds=60)

# Longer than this without a nozzle reading is an outage, and starts that minute again (D7).
_LONGEST_GAP = timedelta(seconds=30)

# The status had no value, or none that says what the printer was doing.
_WITHOUT_STATUS = (None, PrinterStatus.UNKNOWN)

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
            about=print_and_models(session, attempt),
        ),
    )


def _comparable_since(printer: Printer, attempt: Attempt) -> datetime | None:
    """From when on this print runs and the app watches it."""
    if attempt.started_at is None or printer.watch_started_at is None:
        return None

    return max(attempt.started_at, printer.watch_started_at)


def _statuses_before(
    session: Session, printer: Printer, observation: PrinterObservation, attempt: Attempt
) -> list[Observation]:
    """The statuses of the minute before, newest first. Without any, the one right before."""
    since = _comparable_since(printer, attempt)

    if since is None:
        return []

    earlier = (
        select(Observation)
        .where(
            Observation.printer_id == printer.id,
            Observation.observed_at >= since,
            Observation.observed_at < observation.observed_at,
        )
        .order_by(Observation.observed_at.desc())
    )
    window_start = observation.observed_at - _TEMPERATURE_WINDOW
    statuses = list(session.scalars(earlier.where(Observation.observed_at >= window_start)))

    return statuses or list(session.scalars(earlier.limit(1)))


def _readings_before(
    session: Session, printer: Printer, observation: PrinterObservation, attempt: Attempt
) -> list[float]:
    """What the nozzle is compared with: its readings while this same print was printing.

    Only as far back as there was no pause and no outage. A failed look leaves no status, so it
    shows only as the time between two readings.
    """
    readings: list[float] = []
    next_reading_at = observation.observed_at
    is_value_missing = False

    for status in _statuses_before(session, printer, observation, attempt):
        if status.status in _WITHOUT_STATUS:
            is_value_missing = True
            continue

        if status.status != PrinterStatus.PRINTING:
            break

        if status.nozzle_c is None:
            is_value_missing = True
            continue

        # A recording has minutes between two moments, and nothing was missed in between.
        can_be_outage = is_value_missing or not printer.has_recording_clock

        if can_be_outage and next_reading_at - status.observed_at > _LONGEST_GAP:
            break

        readings.append(status.nozzle_c)
        next_reading_at = status.observed_at
        is_value_missing = False

    return readings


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
    """Closes a temperature alert once the nozzle stayed near its earlier value.

    Pausing the monitoring closes the alert at once, but the drop on the timeline goes on until
    the nozzle is seen to be back.
    """
    key = f"{AlertCategory.TEMPERATURE}:{attempt.id}"
    current = alerts.unfinished_alert(session, key)
    nozzle = observation.nozzle_c.value

    if nozzle is None:
        return

    if current is None:
        before_c = stretches.nozzle_before_drop(session, attempt)
    else:
        before_c = current.evidence["before_c"]

    if before_c is None:
        return

    if before_c - nozzle > _TEMPERATURE_BACK_WITHIN_C:
        if current is not None:
            alerts.recovering(session, key, None)

        return

    stretches.nozzle_is_back(session, attempt, observation.observed_at)

    if current is None:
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


def _is_news(current: OpenAlert | None, nozzle_c: float, before_c: float) -> bool:
    """While the same drop goes on, only a lower reading adds something to its alert."""
    return (
        current is None
        or current.back_since is not None
        or nozzle_c < current.evidence["nozzle_c"]
        or before_c > current.evidence["before_c"]
    )


def _check_temperature(
    session: Session,
    observation: PrinterObservation,
    attempt: Attempt,
    settings: PrinterSettings,
    readings_before: list[float],
) -> None:
    """Compares the nozzle with the highest reading before it, so a drop in small steps shows."""
    nozzle = observation.nozzle_c.value
    highest = max(readings_before, default=None)

    if nozzle is None or highest is None or highest - nozzle < settings.temperature_drop_c:
        _check_temperature_back(
            session,
            attempt,
            observation,
            settings,
            follows_directly=bool(readings_before),
        )
        return

    # A further drop keeps the value from before the first one, or a partial recovery would pass
    # for a full one.
    current = alerts.unfinished_alert(session, f"{AlertCategory.TEMPERATURE}:{attempt.id}")
    before_c = highest if current is None else max(highest, current.evidence["before_c"])

    if not _is_news(current, nozzle, before_c):
        return

    _report_reading(
        session,
        attempt,
        observation,
        AlertCategory.TEMPERATURE,
        "Nozzle temperature dropped",
        f"Nozzle {nozzle:g} °C, down {before_c - nozzle:g} °C from {before_c:g} °C.",
        {"nozzle_c": nozzle, "before_c": before_c},
    )
    stretches.nozzle_dropped(
        session,
        attempt,
        observation.observed_at,
        before_c=before_c,
        now_c=nozzle,
        goes_on=current is not None and current.back_since is None,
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
    stretches.finish_moved(
        session, attempt, observation.observed_at, before_at=reference_at, now_at=finish_at
    )
    alerts.keep_finish_reference(session, attempt.id, finish_at)


def check_readings(
    session: Session,
    printer: Printer,
    observation: PrinterObservation,
    attempt: Attempt,
    settings: PrinterSettings,
) -> None:
    """Checks a new status of the running print, after it was stored."""
    _check_pause(session, attempt, observation)

    if observation.status.value != PrinterStatus.PRINTING:
        return

    readings_before = _readings_before(session, printer, observation, attempt)
    _check_temperature(session, observation, attempt, settings, readings_before)
    _check_finish(session, observation, attempt, settings)
