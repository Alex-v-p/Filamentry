"""Stores one look at a printer, in one transaction. Delivering it again changes nothing."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.core.signals import SignalState
from filamentry.printer import alerting, frames, signals, stretches, tracking
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import (
    CameraFrame,
    Capability,
    CapabilitySupport,
    PrinterObservation,
    RaisedFinding,
)
from filamentry.printer.models import Attempt, Observation, Printer


@dataclass(frozen=True)
class Look:
    """What one round with a provider returned. ``error`` is safe to show: no address in it."""

    observation: PrinterObservation | None
    frame: CameraFrame | None = None
    findings: tuple[RaisedFinding, ...] = ()
    error: str | None = None
    camera_error: str | None = None
    # False while that stream waits after a failure.
    asked_telemetry: bool = True
    asked_camera: bool = True
    # The printer said something, even if it could not be understood.
    answered: bool = False
    resume_state: dict[str, str | int] = field(default_factory=dict)


@dataclass(frozen=True)
class _Stored:
    """A new observation, and the print that runs according to it."""

    observation: PrinterObservation
    attempt: Attempt | None


CAMERA_PREFIX = "Camera: "


def has_camera(printer: Printer) -> bool:
    support = printer.capabilities.get(Capability.CAMERA)

    return support != CapabilitySupport.UNSUPPORTED


def _remember(session: Session, printer: Printer, observation: PrinterObservation) -> bool:
    """Adds the point to the time series. False when this observation was delivered before."""
    created = session.execute(
        insert(Observation)
        .values(
            id=new_id(),
            printer_id=printer.id,
            observation_key=observation.observation_key,
            observed_at=observation.observed_at,
            status=observation.status.value,
            raw_status=observation.raw_status,
            progress_pct=observation.progress_pct.value,
            remaining_s=observation.remaining_s.value,
            nozzle_c=observation.nozzle_c.value,
            bed_c=observation.bed_c.value,
            job_external_id=observation.job.external_id if observation.job else None,
            created_at=utc_now(),
        )
        .on_conflict_do_nothing(
            index_elements=[Observation.printer_id, Observation.observation_key]
        )
        .returning(Observation.id)
    ).scalar_one_or_none()

    return created is not None


def _prune(session: Session, printer: Printer, limit: int) -> None:
    oldest_kept = session.scalar(
        select(Observation.observed_at)
        .where(Observation.printer_id == printer.id)
        .order_by(Observation.observed_at.desc())
        .offset(limit - 1)
        .limit(1)
    )

    if oldest_kept is not None:
        session.execute(
            delete(Observation).where(
                Observation.printer_id == printer.id, Observation.observed_at < oldest_kept
            )
        )


def _apply_observation(
    session: Session,
    printer: Printer,
    observation: PrinterObservation,
    settings: PrinterSettings,
) -> _Stored | None:
    """None for a repeat or an older observation: attempts only move forward."""
    is_new = _remember(session, printer, observation)
    latest = printer.last_observed_at

    if not is_new or (latest is not None and observation.observed_at <= latest):
        return None

    previous = printer.signals
    printer.signals = signals.updated_signals(previous, observation)
    printer.last_observed_at = observation.observed_at
    printer.clock_at = observation.observed_at
    printer.clock_wall_at = utc_now()
    had_contact = previous.get("status", {}).get("reported") == SignalState.FRESH
    attempt = tracking.track(
        session, printer, observation, had_contact=had_contact, last_look_at=latest
    )
    _prune(session, printer, settings.history_limit)

    return _Stored(observation, attempt)


def _keep_frame(session: Session, printer: Printer, look: Look, settings: PrinterSettings) -> bool:
    """Stores an acceptable picture. Returns whether it is good: present, new enough, moving."""
    frame = look.frame
    printer.camera_missing = True

    if frame is None:
        return False

    usable = len(frame.data) <= settings.max_frame_bytes and frames.is_allowed_image(
        frame.media_type, frame.data, simulated=printer.simulated
    )

    if not usable:
        printer.diagnostics = [
            *printer.diagnostics,
            f"{CAMERA_PREFIX}it sent a picture the app cannot accept.",
        ]
        return False

    printer.camera_missing = False
    frames.store(session, printer, frame)

    return not is_frozen(printer, frame, settings)


def is_frozen(printer: Printer, frame: CameraFrame, settings: PrinterSettings) -> bool:
    """The same picture for too long: the feed may hang while looking alive."""
    if printer.frame_key != frame.frame_key or printer.frame_key_since is None:
        return False

    age_s = (frame.received_at - printer.frame_key_since).total_seconds()

    return age_s >= settings.frozen_after_s


def _retry_at(failures: int, settings: PrinterSettings) -> datetime:
    """Slow, growing retries: a restarting loop must not crowd the printer's connections."""
    wait_s = min(settings.poll_s * 2 ** min(failures, 10), settings.max_retry_s)

    return utc_now() + timedelta(seconds=wait_s)


def _record_connection(
    printer: Printer, look: Look, stored: _Stored | None, settings: PrinterSettings
) -> None:
    now = signals.printer_now(printer)

    if printer.watch_started_at is None:
        # A new status arrived a moment before now, and is the first that counts.
        printer.watch_started_at = stored.observation.observed_at if stored else now

    if look.observation is not None or look.frame is not None or look.answered:
        printer.last_contact_at = now

    if look.asked_camera:
        if look.camera_error is None:
            printer.camera_failures = 0
            printer.camera_retry_after = None
        else:
            printer.camera_failures += 1
            printer.camera_retry_after = _retry_at(printer.camera_failures, settings)

    if not look.asked_telemetry:
        return

    if look.error is None:
        # "Not set up" or "code refused" is an answer of the provider, not a connection.
        if look.observation is None or look.observation.status.state is not SignalState.FRESH:
            return

        if printer.consecutive_failures:
            printer.reconnect_count += 1

        printer.consecutive_failures = 0
        printer.retry_after = None
        printer.last_success_at = now
        return

    printer.consecutive_failures += 1
    printer.last_error = look.error
    printer.last_error_at = now
    printer.retry_after = _retry_at(printer.consecutive_failures, settings)


def _diagnostics(printer: Printer, look: Look) -> list[str]:
    """A stream that was not asked keeps saying what was wrong with it."""
    messages = [look.error, look.camera_error]

    if not look.asked_telemetry:
        messages[0] = printer.last_error

    if not look.asked_camera:
        messages[1:] = [
            message for message in printer.diagnostics if message.startswith(CAMERA_PREFIX)
        ]

    return [message for message in messages if message is not None]


def _seen(
    printer: Printer,
    look: Look,
    stored: _Stored | None,
    at: datetime,
    *,
    last_status_at: datetime | None,
    is_camera_good: bool,
) -> stretches.Seen:
    """What this look says for the times without contact. Call it before the outages are tracked."""
    is_repeat = stored is None and look.asked_telemetry and look.error is None
    # A recording that can't be read, or is read again, stands still.
    says_nothing_new = is_repeat or (printer.has_recording_clock and stored is None)
    watched_since = printer.watch_started_at or at
    is_status_good = (
        stored is not None and printer.signals["status"]["reported"] == SignalState.FRESH
    )

    return stretches.Seen(
        at=at,
        is_status_good=None if says_nothing_new else is_status_good,
        is_camera_good=is_camera_good
        if has_camera(printer) and (is_camera_good or not says_nothing_new)
        else None,
        last_status_at=None if last_status_at is None else max(last_status_at, watched_since),
        last_picture_at=printer.camera_good_at or watched_since,
        status=stored.observation.status.value if stored and is_status_good else None,
        error_code=stored.observation.error_code if stored and is_status_good else None,
    )


def apply(session: Session, printer: Printer, look: Look, settings: PrinterSettings) -> None:
    """The caller holds the printer's row lock, so two workers cannot apply at once."""
    is_first_look = printer.watch_started_at is None
    last_status_at = signals.last_received_at(printer, "status")
    printer.diagnostics = _diagnostics(printer, look)
    stored = None

    if look.observation is not None:
        printer.diagnostics = [*printer.diagnostics, *look.observation.diagnostics]
        stored = _apply_observation(session, printer, look.observation, settings)

    _record_connection(printer, look, stored, settings)

    if look.resume_state:
        printer.provider_state = dict(look.resume_state)

    camera_good = (
        look.asked_camera and has_camera(printer) and _keep_frame(session, printer, look, settings)
    )

    at = stored.observation.observed_at if stored else signals.printer_now(printer)

    if is_first_look:
        stretches.watch_again(session, printer, at)

    alerting.note_look(session, printer, at, settings, is_answered=look.observation is not None)
    seen = _seen(
        printer, look, stored, at, last_status_at=last_status_at, is_camera_good=camera_good
    )
    stretches.note_look(session, printer, seen, settings)
    _raise_alerts(session, printer, look, stored, at, settings, is_camera_good=camera_good)


def _raise_alerts(
    session: Session,
    printer: Printer,
    look: Look,
    stored: _Stored | None,
    at: datetime,
    settings: PrinterSettings,
    *,
    is_camera_good: bool,
) -> None:
    # A repeat carries no news. A failed or skipped round does: the silence is getting longer.
    if stored is None and look.asked_telemetry and look.error is None:
        # Its picture is new all the same. Only a good one counts: a printer that is not set up
        # repeats its answer for ever, and that is no camera outage.
        if is_camera_good:
            alerting.track_outage(
                session, printer, alerting.CAMERA, good=True, at=at, settings=settings
            )

        return

    if stored is not None:
        if stored.attempt is not None:
            alerting.check_readings(session, printer, stored.observation, stored.attempt, settings)

        alerting.report_raised(session, printer, look.findings)

    telemetry_good = (
        stored is not None and printer.signals["status"]["reported"] == SignalState.FRESH
    )
    alerting.track_outage(
        session,
        printer,
        alerting.TELEMETRY,
        good=telemetry_good,
        at=at,
        settings=settings,
    )

    if has_camera(printer):
        alerting.track_outage(
            session,
            printer,
            alerting.CAMERA,
            good=is_camera_good,
            at=at,
            settings=settings,
            printer_answered=telemetry_good,
        )
