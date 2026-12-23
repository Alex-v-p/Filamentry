"""The printer status in the header (D1, "Header parts"). Facts only: the web app has the words."""

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from filamentry.alerts import service as alerts
from filamentry.core.clock import utc_now
from filamentry.core.signals import Reading, SignalState
from filamentry.printer import service, signals
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import (
    AttemptOrigin,
    AttemptState,
    Capability,
    CapabilitySupport,
    PrinterStatus,
    SourceKind,
)
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.schemas import HeaderLastPrint, HeaderResult, HeaderState, HeaderStatus

# How the providers say that every connection of the printer is taken (``cc2_link.py``).
_NO_FREE_CONNECTION = "All connection places of the printer are in use."

# A print logged while the status was on its way ends a moment after the printer's "now".
_CLOCK_TOLERANCE = timedelta(minutes=1)

_STATES = {
    PrinterStatus.PREPARING: HeaderState.PREPARING,
    PrinterStatus.PRINTING: HeaderState.PRINTING,
    PrinterStatus.PAUSED: HeaderState.PAUSED,
    PrinterStatus.IDLE: HeaderState.IDLE,
    PrinterStatus.FINISHED: HeaderState.IDLE,
    PrinterStatus.FAILED: HeaderState.IDLE,
    PrinterStatus.CANCELLED: HeaderState.IDLE,
}

_RESULTS = {
    AttemptState.SUCCEEDED: HeaderResult.FINISHED,
    AttemptState.FAILED: HeaderResult.FAILED,
    AttemptState.CANCELLED: HeaderResult.CANCELLED,
    AttemptState.ENDED_UNKNOWN: HeaderResult.UNKNOWN,
}

_REPORTED_RESULTS = {
    PrinterStatus.FINISHED: HeaderResult.FINISHED,
    PrinterStatus.FAILED: HeaderResult.FAILED,
    PrinterStatus.CANCELLED: HeaderResult.CANCELLED,
}


def current(session: Session) -> HeaderStatus | None:
    """None when no printer is set up."""
    source = service.source_state(session)

    if source.kind is SourceKind.OFF:
        return None

    printer = service.followed_printer(session, source.kind)

    if printer is None:
        return _not_looked_at_yet(source.kind)

    now = signals.printer_now(printer)
    status = _read(printer, "status", Capability.TELEMETRY, now)
    progress = _read(printer, "progress", Capability.PROGRESS, now)
    is_current = status.state is SignalState.FRESH

    return HeaderStatus(
        printer_id=printer.id,
        is_demo=printer.simulated,
        now=now,
        watching_paused=printer.paused,
        watching_paused_until=printer.paused_until if printer.paused else None,
        last_status_at=_entry(printer, "status").get("observed_at"),
        is_outdated=not is_current,
        has_free_connection=not any(
            message.startswith(_NO_FREE_CONNECTION) for message in printer.diagnostics
        ),
        state=_state(status),
        progress_pct=progress.value if progress.state is SignalState.FRESH else None,
        finish_at=_finish_at(printer, now),
        print_name=(_entry(printer, "job").get("value") or {}).get("label"),
        last_print=_last_print(session, printer, now) or _unrecorded_end(printer),
    )


def _not_looked_at_yet(kind: SourceKind) -> HeaderStatus:
    """A printer is set up, but the first look still has to come: "Connecting"."""
    return HeaderStatus(
        printer_id=None,
        is_demo=kind is SourceKind.DEMO,
        now=utc_now(),
        watching_paused=False,
        watching_paused_until=None,
        last_status_at=None,
        is_outdated=True,
        has_free_connection=True,
        state=HeaderState.UNRECOGNISED,
        progress_pct=None,
        finish_at=None,
        print_name=None,
        last_print=None,
    )


def _entry(printer: Printer, name: str) -> dict[str, Any]:
    return printer.signals.get(name) or {}


def _read(printer: Printer, name: str, capability: Capability, now: datetime) -> Reading[Any]:
    is_supported = printer.capabilities.get(capability) != CapabilitySupport.UNSUPPORTED

    return signals.read_signal(printer, name, now, get_printer_settings(), supported=is_supported)


def _state(status: Reading[Any]) -> HeaderState:
    """A status without a value, or with a code nobody knows, is never read as idle."""
    if status.value is None:
        return HeaderState.UNRECOGNISED

    return _STATES.get(PrinterStatus(status.value), HeaderState.UNRECOGNISED)


def _finish_at(printer: Printer, now: datetime) -> datetime | None:
    remaining = _read(printer, "remaining", Capability.ETA, now)

    if remaining.state is not SignalState.FRESH or remaining.observed_at is None:
        return None

    if remaining.value is None:
        return None

    return remaining.observed_at + timedelta(seconds=float(remaining.value))


def _last_print(session: Session, printer: Printer, now: datetime) -> HeaderLastPrint | None:
    """The newest print that ended. Imported history is no news.

    A print logged by hand beside a recording has today's date. An end that lies after the
    printer's "now" was timed by another clock, so it can't be compared and is left out.
    """
    is_unknown = Attempt.state == AttemptState.ENDED_UNKNOWN
    ended_at = case(
        (is_unknown, func.coalesce(Attempt.ended_after, Attempt.ended_by)),
        else_=func.coalesce(Attempt.ended_by, Attempt.ended_after),
    )
    attempt = session.scalars(
        select(Attempt)
        .where(
            Attempt.printer_id == printer.id,
            Attempt.state != AttemptState.RUNNING,
            Attempt.origin != AttemptOrigin.IMPORTED,
            Attempt.merged_into_id.is_(None),
            ended_at <= now + _CLOCK_TOLERANCE,
        )
        .order_by(ended_at.desc(), Attempt.id.desc())
        .limit(1)
    ).first()

    if attempt is None:
        return None

    return HeaderLastPrint(
        result=_RESULTS[AttemptState(attempt.state)],
        name=attempt.label,
        end_seen=attempt.ended_by is not None and attempt.ended_after == attempt.ended_by,
        last_printing_at=attempt.ended_after,
        first_after_at=attempt.ended_by,
        alert_handled=not _has_new_alert(session, attempt),
    )


def _has_new_alert(session: Session, attempt: Attempt) -> bool:
    """Whether an alert about the end of this print still waits. A print that the owner logged
    has none: he said himself how it ended."""
    waiting = alerts.values_changed_by_result(session, attempt.id)

    return any(value.startswith("alert.seen:") for value in waiting)


def _unrecorded_end(printer: Printer) -> HeaderLastPrint | None:
    """The printer says that a print is over, and there is no record of it: it was never seen
    running. A failure still shows, and never turns into "Idle"."""
    status = _entry(printer, "status")
    result = _REPORTED_RESULTS.get(status.get("value") or PrinterStatus.IDLE)

    if result is None:
        return None

    return HeaderLastPrint(
        result=result,
        name=(_entry(printer, "job").get("value") or {}).get("label"),
        end_seen=False,
        last_printing_at=None,
        first_after_at=status["observed_at"],
        alert_handled=False,
    )
