"""Turns the printer's status fields into an observation. What is not understood stays unknown.

ASSUMPTION(cc2-codes): the state codes mean what elegoo-link says they mean.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from filamentry.core.signals import Provenance, Reading, SignalState
from filamentry.printer.cc2_protocol import number, text, whole_number
from filamentry.printer.contracts import (
    ConnectionProblem,
    ObservedChannel,
    ObservedJob,
    PrinterObservation,
    PrinterStatus,
    ProviderDataError,
)

# The only fields that are kept, so nothing the printer adds can pile up here.
_KEPT = {
    "machine_status": ("status", "sub_status", "exception_status", "progress"),
    "print_status": ("filename", "uuid", "total_duration", "remaining_time_sec"),
    "extruder": ("temperature",),
    "heater_bed": ("temperature",),
}

_MACHINE_IDLE = 1
_MACHINE_PRINTING = 2
_MACHINE_EMERGENCY_STOP = 14
_MACHINE_OTHER_WORK = {0, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 15}

_DOWNLOADING = {1081, 1082, 1086}
_PREPARING = _DOWNLOADING | {1045, 1096, 1405, 1906, 2801, 2802, 2901, 2902}

# While machine status is "printing". "Pausing" and "stopping" have not happened yet, so they
# still print; "resuming" is still paused.
# ASSUMPTION(cc2-outcome): 2077 is a finished print and 2504 a cancelled one. No code for a failed
# print is known, so the app never reports one: such a print ends as "unknown" and the owner says.
_PRINT_PHASES = {
    **dict.fromkeys(_PREPARING, PrinterStatus.PREPARING),
    **dict.fromkeys((0, 1041, 2075, 2402, 2501, 2503), PrinterStatus.PRINTING),
    **dict.fromkeys((2401, 2502, 2505), PrinterStatus.PAUSED),
    2077: PrinterStatus.FINISHED,
    2504: PrinterStatus.CANCELLED,
}

ACTIVE = {PrinterStatus.PREPARING, PrinterStatus.PRINTING, PrinterStatus.PAUSED}
OUTCOMES = {PrinterStatus.FINISHED, PrinterStatus.CANCELLED}

_MAX_CANVASES = 4
_TRAYS_PER_CANVAS = 4
_MAX_CODES = 10
_COLOUR = re.compile(r"#[0-9A-Fa-f]{6}")

# ASSUMPTION(cc2-tray-status): 1 is loaded and 2 is in use. The sources disagree on 0 ("empty" or
# "unknown"), so it stays unknown.
_TRAY_CONDITIONS = {1: "loaded", 2: "loaded"}
_TRAY_IN_USE = 2

type Fields = Mapping[tuple[str, str], object]


def kept_fields(result: dict[str, Any]) -> dict[tuple[str, str], object]:
    """The known fields present in a full status or in a change to it."""
    fields: dict[tuple[str, str], object] = {}

    for section, names in _KEPT.items():
        values = result.get(section)

        if isinstance(values, dict):
            fields |= {(section, name): values[name] for name in names if name in values}

    return fields


def read_state(fields: Fields) -> tuple[PrinterStatus, int | None]:
    """The state and, while printing, the phase code."""
    machine = whole_number(fields.get(("machine_status", "status")))
    phase = whole_number(fields.get(("machine_status", "sub_status")))

    if machine == _MACHINE_IDLE:
        return PrinterStatus.IDLE, None

    if machine == _MACHINE_PRINTING and phase is not None:
        return _PRINT_PHASES.get(phase, PrinterStatus.UNKNOWN), phase

    # Other work, such as loading filament, may happen in the middle of a print: calling it idle
    # would end that print.
    return PrinterStatus.UNKNOWN, phase


@dataclass(frozen=True)
class Snapshot:
    """Everything the printer said up to ``received_at``, on this server's clock."""

    received_at: datetime
    fields: Fields

    @property
    def status(self) -> PrinterStatus:
        return read_state(self.fields)[0]


def _reading[T](value: T | None, at: datetime) -> Reading[T]:
    return Reading(
        state=SignalState.UNKNOWN if value is None else SignalState.FRESH,
        value=value,
        observed_at=at,
        provenance=Provenance.OBSERVED,
    )


def _nothing_to_report[T](at: datetime) -> Reading[T]:
    """Known to be absent: without a print there is no progress."""
    return Reading(state=SignalState.FRESH, observed_at=at, provenance=Provenance.OBSERVED)


def _raw_status(fields: Fields) -> str | None:
    codes = [
        whole_number(fields.get(("machine_status", name))) for name in ("status", "sub_status")
    ]

    if codes[0] is None:
        return None

    return "/".join("?" if code is None else str(code) for code in codes)


def _diagnostics(fields: Fields, status: PrinterStatus) -> tuple[str, ...]:
    messages = []
    machine = whole_number(fields.get(("machine_status", "status")))

    if machine == _MACHINE_EMERGENCY_STOP:
        messages.append("The printer reports an emergency stop.")
    elif machine in _MACHINE_OTHER_WORK:
        messages.append("The printer is busy with something other than printing.")
    elif status is PrinterStatus.UNKNOWN:
        messages.append("The printer reported a state the app does not know.")

    messages += [f"The printer reports error code {code}." for code in _error_codes(fields)]

    return tuple(messages)


def _error_codes(fields: Fields) -> list[int]:
    codes = fields.get(("machine_status", "exception_status"))

    if not isinstance(codes, list):
        return []

    return [code for item in codes[:_MAX_CODES] if (code := whole_number(item, low=1))]


def print_progress(fields: Fields) -> float | None:
    if read_state(fields)[1] in _DOWNLOADING:
        # Here the number is about the download, not the print.
        return None

    return number(fields.get(("machine_status", "progress")), 0, 100)


def named_job(fields: Fields) -> ObservedJob:
    """The print as this status names it. ``cc2_identity`` decides what a missing name means."""
    # ASSUMPTION(cc2-job-id): "uuid" is new for each print, also of the same file.
    # ASSUMPTION(cc2-durations): total_duration is the expected length of the whole print.
    return ObservedJob(
        external_id=text(fields.get(("print_status", "uuid"))),
        label=text(fields.get(("print_status", "filename"))),
        nominal_duration_s=whole_number(fields.get(("print_status", "total_duration")), low=1),
    )


def observation(
    snapshot: Snapshot,
    job: ObservedJob | None,
    channels: Reading[tuple[ObservedChannel, ...]],
    extra_diagnostics: tuple[str, ...] = (),
    *,
    is_job_decided: bool = True,
    print_number: int | None = None,
    start_unseen: bool = False,
) -> PrinterObservation:
    """``is_job_decided``: False while nobody can say which print this is. Then the status is
    unknown to the rest of the app, so that it neither ends nor starts a print."""
    fields = snapshot.fields
    at = snapshot.received_at
    status, phase = read_state(fields)
    progress = _reading(print_progress(fields), at)
    # A remaining time of 0 is only true at the end; before that the printer does not know it yet.
    shortest_s = 0 if status is PrinterStatus.FINISHED else 1
    remaining = _reading(
        whole_number(fields.get(("print_status", "remaining_time_sec")), low=shortest_s), at
    )

    if status is PrinterStatus.IDLE:
        progress = _nothing_to_report(at)
        remaining = _nothing_to_report(at)
    elif phase in _DOWNLOADING:
        # Also about the download.
        remaining = _reading(None, at)

    return PrinterObservation(
        # The receipt time is the only thing that makes a look unique; ids restart with the printer.
        observation_key=f"cc2:{at.isoformat()}",
        observed_at=at,
        status=Reading(
            state=SignalState.FRESH,
            value=status if is_job_decided else PrinterStatus.UNKNOWN,
            observed_at=at,
            provenance=Provenance.OBSERVED,
        ),
        raw_status=_raw_status(fields),
        error_code=", ".join(str(code) for code in _error_codes(fields)) or None,
        job=job,
        print_number=print_number,
        start_unseen=start_unseen,
        progress_pct=progress,
        remaining_s=remaining,
        nozzle_c=_reading(number(fields.get(("extruder", "temperature")), -50, 600), at),
        bed_c=_reading(number(fields.get(("heater_bed", "temperature")), -50, 300), at),
        channels=channels,
        diagnostics=(*extra_diagnostics, *_diagnostics(fields, status)),
    )


def without_status(
    key: str,
    at: datetime,
    state: SignalState,
    diagnostic: str,
    problem: ConnectionProblem | None = None,
) -> PrinterObservation:
    """The app knows why there is no status, and nothing else."""
    absent: Reading[Any] = Reading(state=state, observed_at=at)

    return PrinterObservation(
        observation_key=key,
        observed_at=at,
        status=absent,
        job=None,
        progress_pct=absent,
        remaining_s=absent,
        nozzle_c=absent,
        bed_c=absent,
        channels=absent,
        diagnostics=(diagnostic,),
        problem=problem,
    )


def read_channels(result: dict[str, Any]) -> tuple[ObservedChannel, ...]:
    """The trays of every connected CANVAS. It never says which spool is in one."""
    info = result.get("canvas_info")
    canvases = info.get("canvas_list") if isinstance(info, dict) else None

    if not isinstance(canvases, list):
        raise ProviderDataError

    channels: dict[int, ObservedChannel] = {}

    for canvas in canvases[:_MAX_CANVASES]:
        if not isinstance(canvas, dict) or whole_number(canvas.get("connected")) != 1:
            continue

        canvas_id = whole_number(canvas.get("canvas_id"), high=_MAX_CANVASES - 1)
        trays = canvas.get("tray_list")

        if canvas_id is None or not isinstance(trays, list):
            raise ProviderDataError

        for tray in trays[:_TRAYS_PER_CANVAS]:
            channel = _channel(canvas_id, tray)
            channels[channel.channel] = channel

    return tuple(channels[key] for key in sorted(channels))


def _channel(canvas_id: int, tray: object) -> ObservedChannel:
    if not isinstance(tray, dict):
        raise ProviderDataError

    tray_id = whole_number(tray.get("tray_id"), high=_TRAYS_PER_CANVAS - 1)

    if tray_id is None:
        raise ProviderDataError

    status = whole_number(tray.get("status"))
    names = [text(tray.get("brand")), text(tray.get("filament_name"))]
    colour = text(tray.get("filament_color"))

    return ObservedChannel(
        # ASSUMPTION(cc2-tray-number): trays count from 0 here and from 1 on the machine.
        channel=canvas_id * _TRAYS_PER_CANVAS + tray_id + 1,
        condition="unknown" if status is None else _TRAY_CONDITIONS.get(status, "unknown"),
        label=" ".join(name for name in names if name) or None,
        colour_name=colour if colour and _COLOUR.fullmatch(colour) else None,
        active=status == _TRAY_IN_USE,
    )
