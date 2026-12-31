"""Stores one look at a printer, in one transaction. Delivering it again changes nothing."""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core.clock import utc_now
from filamentry.core.ids import new_id
from filamentry.core.signals import SignalState
from filamentry.printer import alerting, frames, kept_pictures, signals, stretches, tracking
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import (
    CameraFrame,
    Capability,
    CapabilitySupport,
    ConnectionProblem,
    PrinterObservation,
    RaisedFinding,
)
from filamentry.printer.models import Attempt, Observation, Printer
from filamentry.printer.picture_rhythm import CameraRest


@dataclass(frozen=True)
class Look:
    """What one round with a provider returned. ``error`` is safe to show: no address in it."""

    observation: PrinterObservation | None
    frame: CameraFrame | None = None
    findings: tuple[RaisedFinding, ...] = ()
    error: str | None = None
    problem: ConnectionProblem | None = None
    camera_error: str | None = None
    camera_problem: ConnectionProblem | None = None
    # False while that stream waits after a failure.
    asked_telemetry: bool = True
    asked_camera: bool = True
    # The camera isn't asked, because no picture is needed now. That is no failure.
    camera_rest: CameraRest | None = None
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


def _prune(session: Session, printer: Printer, now: datetime, settings: PrinterSettings) -> None:
    """Removes a status only when it is old and there are enough newer ones."""
    oldest_kept = session.scalar(
        select(Observation.observed_at)
        .where(Observation.printer_id == printer.id)
        .order_by(Observation.observed_at.desc())
        .offset(settings.history_limit - 1)
        .limit(1)
    )

    if oldest_kept is not None:
        session.execute(
            delete(Observation).where(
                Observation.printer_id == printer.id,
                Observation.observed_at < oldest_kept,
                Observation.observed_at < now - timedelta(seconds=settings.history_s),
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
    _prune(session, printer, observation.observed_at, settings)

    return _Stored(observation, attempt)


def _keep_frame(session: Session, printer: Printer, look: Look, settings: PrinterSettings) -> bool:
    """Stores an acceptable picture. Returns whether it is good: present, new enough, moving."""
    frame = look.frame
    printer.camera_missing = True
    printer.camera_last_problem = look.camera_problem or ConnectionProblem.NO_ANSWER

    if frame is None:
        printer.unreadable_frames += look.camera_problem is ConnectionProblem.DAMAGED_PICTURES
        return False

    usable = len(frame.data) <= settings.max_frame_bytes and frames.is_allowed_image(
        frame.media_type, frame.data, simulated=printer.simulated
    )

    if not usable:
        printer.diagnostics = [
            *printer.diagnostics,
            f"{CAMERA_PREFIX}it sent a picture the app cannot accept.",
        ]
        printer.camera_last_problem = ConnectionProblem.DAMAGED_PICTURES
        printer.unreadable_frames += 1
        return False

    printer.camera_missing = False
    printer.unreadable_frames = 0
    frames.store(session, printer, frame)

    if is_frozen(printer, frame, settings):
        printer.camera_last_problem = ConnectionProblem.SAME_PICTURE
        return False

    printer.camera_last_problem = None
    kept_pictures.keep(session, printer, frame, settings)

    return True


def is_frozen(printer: Printer, frame: CameraFrame, settings: PrinterSettings) -> bool:
    """The same picture for too long: the feed may hang while looking alive."""
    if printer.frame_key != frame.frame_key or printer.frame_key_since is None:
        return False

    age_s = (frame.received_at - printer.frame_key_since).total_seconds()

    return age_s >= settings.frozen_after_s


def _next_try(
    printer: Printer, problem: ConnectionProblem | None, settings: PrinterSettings
) -> datetime:
    """Every 30 s; a printer without a free connection is left alone longer after each try."""
    now = utc_now()

    # "Try now" was one look more. The planned ones stay where they are.
    if printer.retry_after is not None and printer.retry_after > now:
        return printer.retry_after

    if problem is not ConnectionProblem.NO_FREE_CONNECTION:
        printer.full_tries = 0

        return now + timedelta(seconds=settings.retry_s)

    waits_s = settings.full_retry_s
    wait_s = waits_s[min(printer.full_tries, len(waits_s) - 1)]
    printer.full_tries += 1

    return now + timedelta(seconds=wait_s)


# The printer or its camera said something, even if it could not be used.
_ANSWERS = (
    ConnectionProblem.REFUSED,
    ConnectionProblem.NO_FREE_CONNECTION,
    ConnectionProblem.UNREADABLE_STATUS,
    ConnectionProblem.DAMAGED_PICTURES,
    ConnectionProblem.SAME_PICTURE,
)


def _record_connection(
    printer: Printer, look: Look, stored: _Stored | None, settings: PrinterSettings
) -> None:
    now = signals.printer_now(printer)
    printer.look_now_at = None

    if printer.watch_started_at is None:
        # A new status arrived a moment before now, and is the first that counts.
        printer.watch_started_at = stored.observation.observed_at if stored else now

    if look.asked_camera:
        _record_camera_answer(printer, look, now, settings)

    if not look.asked_telemetry:
        return

    observation = look.observation
    problem = look.problem or (observation.problem if observation else None)

    if observation is not None or problem in _ANSWERS:
        printer.last_contact_at = now

    # "Not set up" is an answer of the provider, not of the printer.
    is_received = observation is not None and observation.status.state is SignalState.FRESH

    if is_received or problem in _ANSWERS:
        printer.status_last_contact_at = now

    if look.error is None and problem is None:
        if not is_received:
            return

        if printer.consecutive_failures:
            printer.reconnect_count += 1

        printer.consecutive_failures = 0
        printer.full_tries = 0
        printer.last_problem = None
        printer.retry_after = None
        printer.last_success_at = now
        return

    printer.consecutive_failures += 1
    printer.last_problem = problem
    printer.last_error = look.error or next(
        iter(observation.diagnostics if observation else ()), None
    )
    printer.last_error_at = now
    printer.retry_after = _next_try(printer, problem, settings)


def _record_camera_answer(
    printer: Printer, look: Look, now: datetime, settings: PrinterSettings
) -> None:
    if look.frame is not None or look.camera_problem in _ANSWERS:
        printer.camera_last_contact_at = now
        printer.last_contact_at = now

    if look.camera_error is None:
        printer.camera_failures = 0
        printer.camera_retry_after = None
        return

    printer.camera_failures += 1

    if printer.camera_retry_after is None or printer.camera_retry_after <= utc_now():
        printer.camera_retry_after = utc_now() + timedelta(seconds=settings.retry_s)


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
    # A picture that nobody needs isn't missing.
    is_camera_silent = has_camera(printer) and look.camera_rest is None and not says_nothing_new
    tells_about_camera = is_camera_good or is_camera_silent
    is_status_good = (
        stored is not None and printer.signals["status"]["reported"] == SignalState.FRESH
    )

    return stretches.Seen(
        at=at,
        is_status_good=None if says_nothing_new else is_status_good,
        is_camera_good=is_camera_good if tells_about_camera else None,
        is_camera_idle=look.camera_rest is CameraRest.IDLE,
        last_status_at=last_status_at,
        last_picture_at=printer.camera_good_at,
        watched_since=printer.watch_started_at or at,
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

    if look.camera_rest is CameraRest.IDLE and not printer.camera_outage_open:
        # Nothing is missing while nothing prints, so the wait for a picture begins only then.
        printer.camera_good_at = at

    if has_camera(printer) and look.camera_rest is None:
        alerting.track_outage(
            session,
            printer,
            alerting.CAMERA,
            good=is_camera_good,
            at=at,
            settings=settings,
            printer_answered=telemetry_good,
        )
