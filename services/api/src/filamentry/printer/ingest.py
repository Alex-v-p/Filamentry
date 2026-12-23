"""Stores one look at a printer, in one transaction. Delivering it again changes nothing."""

from dataclasses import dataclass, field
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.core.signals import SignalState
from filamentry.printer import alerting, frames, signals, tracking
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import (
    CameraFrame,
    Capability,
    CapabilitySupport,
    PrinterObservation,
    RaisedFinding,
)
from filamentry.printer.models import Observation, Printer


@dataclass(frozen=True)
class Look:
    """What one round with a provider returned. ``error`` is safe to show: no address in it."""

    observation: PrinterObservation | None
    frame: CameraFrame | None = None
    findings: tuple[RaisedFinding, ...] = ()
    error: str | None = None
    camera_error: str | None = None
    resume_state: dict[str, str | int] = field(default_factory=dict)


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
) -> bool:
    """False for a repeat or an older observation: attempts only move forward."""
    is_new = _remember(session, printer, observation)
    latest = printer.last_observed_at

    if not is_new or (latest is not None and observation.observed_at <= latest):
        return False

    previous = printer.signals
    printer.signals = signals.updated_signals(previous, observation)
    printer.last_observed_at = observation.observed_at
    printer.clock_at = observation.observed_at
    printer.clock_wall_at = utc_now()
    attempt = tracking.track(session, printer, observation)

    if attempt is not None:
        alerting.check_readings(session, printer, previous, observation, attempt, settings)

    _prune(session, printer, settings.history_limit)

    return True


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
            "The camera sent a picture the app cannot accept.",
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


def _record_connection(printer: Printer, look: Look, settings: PrinterSettings) -> None:
    now = signals.printer_now(printer)
    printer.watch_started_at = printer.watch_started_at or now
    printer.last_contact_at = now

    if look.error is None:
        if printer.consecutive_failures:
            printer.reconnect_count += 1

        printer.consecutive_failures = 0
        printer.retry_after = None
        printer.last_success_at = now
        return

    printer.consecutive_failures += 1
    printer.last_error = look.error
    printer.last_error_at = now
    # Slow, growing retries: a restarting loop must not crowd the printer's connections.
    wait_s = min(settings.poll_s * 2 ** min(printer.consecutive_failures, 10), settings.max_retry_s)
    printer.retry_after = utc_now() + timedelta(seconds=wait_s)


def apply(session: Session, printer: Printer, look: Look, settings: PrinterSettings) -> None:
    """The caller holds the printer's row lock, so two workers cannot apply at once."""
    printer.diagnostics = [
        message for message in (look.error, look.camera_error) if message is not None
    ]
    applied = False

    if look.observation is not None:
        printer.diagnostics = [*printer.diagnostics, *look.observation.diagnostics]
        applied = _apply_observation(session, printer, look.observation, settings)

    _record_connection(printer, look, settings)

    if look.resume_state:
        printer.provider_state = dict(look.resume_state)

    camera_good = has_camera(printer) and _keep_frame(session, printer, look, settings)

    # A repeat carries no news. A failed round does: the silence is getting longer.
    if not applied and look.error is None:
        return

    at = signals.printer_now(printer)

    if applied and look.observation is not None:
        at = look.observation.observed_at
        alerting.report_raised(session, printer, look.findings)

    telemetry_good = applied and printer.signals["status"]["reported"] == SignalState.FRESH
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
            session, printer, alerting.CAMERA, good=camera_good, at=at, settings=settings
        )
