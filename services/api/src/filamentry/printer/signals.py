"""The latest value of each live signal, and how far it can be trusted right now."""

from datetime import datetime, timedelta
from typing import Any

from filamentry.core.clock import utc_now
from filamentry.core.signals import CLOCK_TOLERANCE_S, Provenance, Reading, SignalState
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import PrinterObservation
from filamentry.printer.models import Printer


def printer_now(printer: Printer) -> datetime:
    """ "Now" on the provider's clock: the recording's for a replay, the server's otherwise."""
    # A real printer's status is stored a few seconds after it arrived, so it cannot give "now".
    if not printer.simulated or printer.clock_at is None or printer.clock_wall_at is None:
        return utc_now()

    return printer.clock_at + (utc_now() - printer.clock_wall_at)


def step_reached(printer: Printer) -> datetime:
    """The step a replay's recording is at; the server's clock for a real printer."""
    if not printer.simulated or printer.clock_at is None:
        return utc_now()

    return printer.clock_at


def furthest_reached(printer: Printer) -> datetime:
    """How far a replay's recording got; the server's clock for a real printer."""
    if not printer.simulated or printer.last_observed_at is None:
        return utc_now()

    return printer.last_observed_at


def _entry(previous: dict[str, Any] | None, reading: Reading[Any], at: datetime) -> dict[str, Any]:
    """A reported value or explicit unknown replaces the old reading."""
    if reading.state in (SignalState.FRESH, SignalState.UNKNOWN):
        is_fresh = reading.state is SignalState.FRESH
        value = reading.model_dump(mode="json")["value"] if is_fresh else None
        reported = SignalState.FRESH if value is not None else SignalState.UNKNOWN

        # Whether this printer ever gave it: a value goes when there is nothing to tell.
        was_seen = value is not None or bool(previous and previous.get("was_seen"))

        return {
            "value": value,
            "observed_at": at.isoformat() if is_fresh else None,
            "reported": reported,
            "was_seen": was_seen,
        }

    kept = dict(previous or {"value": None, "observed_at": None})

    # Older stored entries may still hold the value that an unknown report replaced.
    if kept.get("reported") == SignalState.UNKNOWN:
        kept.update(value=None, observed_at=None)

    return {**kept, "reported": reading.state}


def updated_signals(
    current: dict[str, Any], observation: PrinterObservation
) -> dict[str, dict[str, Any]]:
    job = None if observation.job is None else observation.job.model_dump(mode="json")
    readings: dict[str, Reading[Any]] = {
        "status": observation.status,
        "job": Reading(state=observation.status.state, value=job),
        "progress": observation.progress_pct,
        "remaining": observation.remaining_s,
        "nozzle": observation.nozzle_c,
        "bed": observation.bed_c,
        "channels": observation.channels,
        # None is an answer here too: the printer reports no error.
        "error_code": Reading(state=observation.status.state, value=observation.error_code),
    }

    return {
        name: _entry(current.get(name), reading, observation.observed_at)
        for name, reading in readings.items()
    }


def last_received_at(printer: Printer, name: str) -> datetime | None:
    """When its last value came, however old that is."""
    received_at = (printer.signals.get(name) or {}).get("observed_at")

    return None if received_at is None else datetime.fromisoformat(received_at)


def age_state(
    observed_at: datetime, now: datetime, stale_after_s: int, unavailable_after_s: int
) -> SignalState:
    age = now - observed_at

    if age > timedelta(seconds=unavailable_after_s):
        return SignalState.UNAVAILABLE

    # A time in the future is a clock problem, not a sign of freshness.
    if age > timedelta(seconds=stale_after_s) or age < -timedelta(seconds=CLOCK_TOLERANCE_S):
        return SignalState.STALE

    return SignalState.FRESH


def read_signal(
    printer: Printer,
    name: str,
    now: datetime,
    settings: PrinterSettings,
    *,
    supported: bool,
) -> Reading[Any]:
    """The signal as the screen may show it: only fresh and stale readings carry a value."""
    provenance = Provenance.SIMULATED if printer.simulated else Provenance.OBSERVED

    if not supported:
        return Reading(state=SignalState.UNSUPPORTED)

    entry = printer.signals.get(name)

    if entry is None:
        return Reading(state=SignalState.UNKNOWN)

    reported = SignalState(entry["reported"])

    if reported in (SignalState.UNKNOWN, SignalState.PERMISSION_DENIED):
        return Reading(state=reported)

    # Never seen a value: the reason the provider gave is all there is.
    if entry["observed_at"] is None:
        return Reading(state=reported)

    observed_at = datetime.fromisoformat(entry["observed_at"])
    state: SignalState = age_state(
        observed_at, now, settings.telemetry_stale_s, settings.telemetry_unavailable_s
    )

    if state is SignalState.FRESH and reported is not SignalState.FRESH:
        state = SignalState.STALE

    shows_value = state in (SignalState.FRESH, SignalState.STALE)

    return Reading(
        state=state,
        value=entry["value"] if shows_value else None,
        observed_at=observed_at,
        provenance=provenance,
    )


def fresh_finish_at(remaining: Reading[int]) -> datetime | None:
    if (
        remaining.state is not SignalState.FRESH
        or remaining.value is None
        or remaining.observed_at is None
    ):
        return None

    return remaining.observed_at + timedelta(seconds=remaining.value)
