"""What the app makes of the printer's answers: nothing the printer sends is trusted."""

from typing import Any

import pytest

from filamentry.core.signals import SignalState
from filamentry.printer.cc2_protocol import (
    MAX_MESSAGE_BYTES,
    ProviderDataError,
    decode_answer,
)
from filamentry.printer.contracts import PrinterStatus
from tests.test_printer_cc2_support import (
    FakePrinter,
    canvas,
    fake_printer,
    machine,
    observer_of,
    printing,
)

__all__ = ["fake_printer"]

NEVER = 3600


def test_a_running_print_is_read(fake_printer: FakePrinter) -> None:
    seen = observer_of(fake_printer).observe()

    assert seen.status.value is PrinterStatus.PRINTING
    assert seen.raw_status == "2/2075"
    assert seen.job is not None
    assert seen.job.label == "bracket.gcode"
    assert seen.job.external_id == "00000000-0000-4000-8000-000000000001"
    assert seen.job.nominal_duration_s == 8000
    assert (seen.progress_pct.value, seen.remaining_s.value) == (45, 4400)
    assert (seen.nozzle_c.value, seen.bed_c.value) == (239.5, 70)
    assert seen.nozzle_c.state is SignalState.FRESH


@pytest.mark.parametrize(
    ("status", "phase", "expected"),
    [
        (1, 0, PrinterStatus.IDLE),
        (2, 1045, PrinterStatus.PREPARING),
        (2, 2501, PrinterStatus.PRINTING),
        (2, 2502, PrinterStatus.PAUSED),
        (2, 2077, PrinterStatus.FINISHED),
        (2, 2504, PrinterStatus.CANCELLED),
        # Known work that is not a print, codes nobody knows, and wrong types.
        (0, 0, PrinterStatus.UNKNOWN),
        (3, 1133, PrinterStatus.UNKNOWN),
        (14, 0, PrinterStatus.UNKNOWN),
        (99, 0, PrinterStatus.UNKNOWN),
        (2, 9999, PrinterStatus.UNKNOWN),
        (2, None, PrinterStatus.UNKNOWN),
        ("1", 0, PrinterStatus.UNKNOWN),
        (True, 0, PrinterStatus.UNKNOWN),
        (None, None, PrinterStatus.UNKNOWN),
    ],
)
def test_an_unknown_code_is_never_idle_or_done(
    fake_printer: FakePrinter, status: Any, phase: Any, expected: PrinterStatus
) -> None:
    fake_printer.results[1002] = printing(machine_status=machine(status, phase))

    seen = observer_of(fake_printer).observe()

    assert seen.status.value is expected
    assert bool(seen.diagnostics) is (expected is PrinterStatus.UNKNOWN)


@pytest.mark.parametrize("missing", [None, "45", -1, 101, True, 10**400, [], {}])
def test_an_unusable_number_is_unknown_and_not_zero(
    fake_printer: FakePrinter, missing: Any
) -> None:
    fake_printer.results[1002] = printing(
        machine_status=machine(2, 2075, progress=missing),
        print_status={"remaining_time_sec": 0, "total_duration": 0, "filename": 12, "uuid": ""},
        extruder={"temperature": "hot"},
        heater_bed=None,
    )

    seen = observer_of(fake_printer).observe()

    for reading in (seen.progress_pct, seen.remaining_s, seen.nozzle_c, seen.bed_c):
        assert (reading.state, reading.value) == (SignalState.UNKNOWN, None)

    assert seen.job is not None
    assert (seen.job.label, seen.job.external_id, seen.job.nominal_duration_s) == (None,) * 3


def test_a_download_is_not_print_progress(fake_printer: FakePrinter) -> None:
    fake_printer.results[1002] = printing(machine_status=machine(2, 1081, progress=80))

    seen = observer_of(fake_printer).observe()

    assert seen.status.value is PrinterStatus.PREPARING
    assert seen.progress_pct.value is None


def test_a_change_is_merged_into_the_last_full_status(fake_printer: FakePrinter) -> None:
    observer = observer_of(fake_printer, cc2_refresh_s=NEVER)
    first = observer.observe()
    fake_printer.push({"machine_status": {"progress": 46}, "extruder": {"temperature": 241}})

    second = observer.observe()

    assert second.observed_at > first.observed_at
    assert (second.progress_pct.value, second.nozzle_c.value) == (46, 241)
    assert second.status.value is PrinterStatus.PRINTING
    assert second.bed_c.value == 70


def test_silence_is_the_same_look_and_not_a_new_one(fake_printer: FakePrinter) -> None:
    observer = observer_of(fake_printer, cc2_refresh_s=NEVER)

    assert observer.observe().observation_key == observer.observe().observation_key


def test_the_end_of_a_print_is_not_lost_when_idle_follows_at_once(
    fake_printer: FakePrinter,
) -> None:
    observer = observer_of(fake_printer, cc2_refresh_s=NEVER)
    observer.observe()
    fake_printer.push({"machine_status": {"sub_status": 2077, "progress": 100}})
    fake_printer.push({"machine_status": {"status": 1, "sub_status": 0}})

    ended = observer.observe()
    afterwards = observer.observe()

    assert ended.status.value is PrinterStatus.FINISHED
    assert ended.job is not None
    assert afterwards.status.value is PrinterStatus.IDLE
    assert afterwards.observed_at > ended.observed_at


def test_channels_count_from_one_and_keep_doubt(fake_printer: FakePrinter) -> None:
    observer = observer_of(fake_printer)
    observer.observe()
    fake_printer.wait_until_quiet()
    channels = observer.observe().channels

    assert channels.state is SignalState.FRESH
    assert channels.value is not None
    assert [item.channel for item in channels.value] == [1, 2, 3, 4]
    assert [item.condition for item in channels.value] == ["loaded", "loaded", "unknown", "unknown"]
    assert [item.active for item in channels.value] == [False, True, False, False]


@pytest.mark.parametrize(
    ("result", "state"),
    [
        ({"error_code": 1001}, SignalState.UNSUPPORTED),
        ({"error_code": 1009}, SignalState.UNAVAILABLE),
        ({"error_code": 0, "canvas_info": {"canvas_list": "?"}}, SignalState.UNAVAILABLE),
        (canvas(), SignalState.UNAVAILABLE),
        (None, SignalState.UNAVAILABLE),
    ],
)
def test_missing_channels_do_not_cost_the_status(
    fake_printer: FakePrinter, result: dict[str, Any] | None, state: SignalState
) -> None:
    fake_printer.results[2005] = result
    observer = observer_of(fake_printer)
    observer.observe()
    fake_printer.wait_until_quiet()
    seen = observer.observe()

    assert seen.status.state is SignalState.FRESH
    assert (seen.channels.state, seen.channels.value) == (state, None)


def test_another_model_is_mentioned(fake_printer: FakePrinter) -> None:
    fake_printer.results[1001] = {"error_code": 0, "machine_model": "Something else"}

    assert observer_of(fake_printer).observe().diagnostics


@pytest.mark.parametrize("result", [{}, {"error_code": 1009}, {"error_code": "0"}])
def test_a_status_without_success_is_no_status(
    fake_printer: FakePrinter, result: dict[str, Any]
) -> None:
    fake_printer.results[1002] = result

    with pytest.raises(ProviderDataError):
        observer_of(fake_printer).observe()


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"not json",
        b"\xff\xfe",
        b"[]",
        b'{"method": NaN}',
        b"[" * 100_000,
        b'{"method": ' + b"9" * 5000 + b"}",
        b" " * (MAX_MESSAGE_BYTES + 1),
    ],
)
def test_an_unreadable_message_is_a_data_error(payload: bytes) -> None:
    with pytest.raises(ProviderDataError):
        decode_answer(payload)


def test_text_is_bounded_and_printable(fake_printer: FakePrinter) -> None:
    fake_printer.results[1002] = printing(print_status={"filename": "a\x00\x1b\n" + "b" * 5000})

    job = observer_of(fake_printer).observe().job

    assert job is not None and job.label is not None
    assert job.label.startswith("ab")
    assert len(job.label) == 200
