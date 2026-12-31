"""How the connection to a printer is doing: status and camera apart, and what the printer can tell
(D6, "Connection details"). Codes, times and counts; never an address, a code or a serial number.
"""

from datetime import datetime, time
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.errors import ConflictError
from filamentry.core.signals import SignalState
from filamentry.printer import frames, ingest, service, signals, stretches, views
from filamentry.printer.config import PrinterSettings, get_printer_settings
from filamentry.printer.contracts import (
    Capability,
    CapabilitySupport,
    ConnectionProblem,
    StretchKind,
)
from filamentry.printer.fact_schemas import AbilityState, ConnectionDetails, StreamDetails
from filamentry.printer.models import Printer

# What tells whether the printer gives this. The camera is judged by its pictures.
_SIGNALS_OF = {
    Capability.TELEMETRY: ("status",),
    Capability.TEMPERATURES: ("nozzle", "bed"),
    Capability.PROGRESS: ("progress",),
    Capability.ETA: ("remaining",),
    Capability.CHANNELS: ("channels",),
    Capability.JOB_TRANSITIONS: ("job",),
    Capability.DEVICE_ALERTS: (),
}


def details(session: Session, printer_id: UUID) -> ConnectionDetails:
    printer = service.get_printer(session, printer_id)
    settings = get_printer_settings()

    return ConnectionDetails(
        printer=views.printer_view(session, printer),
        watching_paused_until=printer.paused_until if printer.paused else None,
        status=_status(session, printer, settings),
        camera=_camera(session, printer, settings) if ingest.has_camera(printer) else None,
        support={
            Capability(name): _support(printer, Capability(name), CapabilitySupport(base))
            for name, base in printer.capabilities.items()
        },
    )


def look_now(session: Session, printer_id: UUID) -> None:
    """The app's own next look comes right away. Nothing is sent, and the planned looks stay."""
    printer = service.get_printer(session, printer_id, lock=True)

    if printer.paused:
        raise ConflictError(
            "Monitoring is paused, so Filamentry doesn't look.", code="monitoring_paused"
        )

    printer.look_now_at = utc_now()


# --- The two streams ------------------------------------------------------------------------------


def _status(session: Session, printer: Printer, settings: PrinterSettings) -> StreamDetails:
    return StreamDetails(
        usual_every_s=_whole(settings.poll_s),
        last_received_at=signals.last_received_at(printer, "status"),
        last_answer_at=printer.status_last_contact_at,
        lost_today=_lost_today(session, printer, StretchKind.STATUS_GAP),
        tries_since=printer.consecutive_failures,
        next_try_at=None if printer.paused else printer.retry_after,
        unreadable=0,
        problem=_problem(printer.last_problem),
    )


def _camera(session: Session, printer: Printer, settings: PrinterSettings) -> StreamDetails:
    return StreamDetails(
        usual_every_s=_whole(max(settings.poll_s, settings.cc2_camera_interval_s)),
        unwatched_every_s=settings.unwatched_picture_s,
        last_received_at=frames.last_received_at(session, printer.id),
        last_answer_at=printer.camera_last_contact_at,
        lost_today=_lost_today(session, printer, StretchKind.CAMERA_GAP),
        tries_since=printer.camera_failures,
        next_try_at=None if printer.paused else printer.camera_retry_after,
        unreadable=printer.unreadable_frames,
        problem=_problem(printer.camera_last_problem),
    )


def _whole(seconds: float) -> int:
    return max(round(seconds), 1)


def _problem(code: str | None) -> ConnectionProblem | None:
    return None if code is None else ConnectionProblem(code)


def _lost_today(session: Session, printer: Printer, kind: StretchKind) -> int:
    today = signals.printer_now(printer).astimezone(local_timezone()).date()

    return stretches.lost_since(
        session, printer, kind, datetime.combine(today, time.min, local_timezone())
    )


# --- What it can tell -----------------------------------------------------------------------------


def _support(printer: Printer, ability: Capability, base: CapabilitySupport) -> AbilityState:
    if base is CapabilitySupport.UNSUPPORTED:
        return AbilityState.NOT_SUPPORTED

    if ability is Capability.CAMERA:
        was_seen = printer.frame_key is not None
        is_there = printer.camera_last_problem is None and not printer.camera_missing
    else:
        entries = [printer.signals.get(name) or {} for name in _SIGNALS_OF[ability]]
        reported = {entry.get("reported") for entry in entries}

        if SignalState.PERMISSION_DENIED in reported:
            return AbilityState.NO_PERMISSION

        if reported == {SignalState.UNSUPPORTED}:
            return AbilityState.NOT_SUPPORTED

        was_seen = any(entry.get("was_seen") for entry in entries)
        is_there = _is_fresh(printer) and SignalState.UNAVAILABLE not in reported

    # The app expects it of this kind of printer, but this one never showed it.
    if not was_seen and base is CapabilitySupport.UNVERIFIED:
        return AbilityState.NOT_TESTED

    return AbilityState.SUPPORTED if is_there else AbilityState.UNAVAILABLE_NOW


def _is_fresh(printer: Printer) -> bool:
    """An old value counts as unavailable now."""
    status: Any = signals.read_signal(
        printer, "status", signals.printer_now(printer), get_printer_settings(), supported=True
    )

    return status.state in (SignalState.FRESH, SignalState.UNKNOWN)
