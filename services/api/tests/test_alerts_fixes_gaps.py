"""Short gaps between the readings: the nozzle's minute (D7) and pictures during a refusal."""

from datetime import datetime, timedelta

import httpx
import pytest

from filamentry.alerts.contracts import AlertCategory
from filamentry.core.clock import utc_now
from filamentry.printer.contracts import (
    CameraFrame,
    PrinterObservation,
    PrinterStatus,
    ProviderDescription,
)
from tests.test_alerts_support import temperatures
from tests.test_printer_support import (
    START,
    Bench,
    Others,
    bench,
    follow_the_demo,
    incidents_of,
    look,
    others,
    picture,
    printer_settings,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]

TEMPERATURE = AlertCategory.TEMPERATURE
CAMERA = AlertCategory.CAMERA_INTERRUPTED

NO_ANSWER = httpx.ConnectError("synthetic")


@pytest.fixture(autouse=True)
def other_modules(others: Others) -> Others:
    return others


@pytest.fixture
def recording(bench: Bench, monkeypatch: pytest.MonkeyPatch) -> Bench:
    """The same bench, but its looks are the moments of a recording."""
    described = bench.printer.describe()
    simulated = described.model_copy(update={"simulated": True, "has_recording_clock": True})

    def describe() -> ProviderDescription:
        return simulated

    monkeypatch.setattr(bench.printer, "describe", describe)
    follow_the_demo(bench, monkeypatch)

    return bench


def _drops(bench: Bench) -> list[dict[str, float]]:
    return [temperatures(incident) for incident in incidents_of(bench.factory, TEMPERATURE)]


# ── The nozzle ──────────────────────────────────────────────────────────────────────────────────


def test_a_failed_look_in_the_middle_of_a_drop_does_not_hide_it(bench: Bench) -> None:
    for seconds in (0, 2):
        bench.see(look(seconds, nozzle=235))

    bench.see(NO_ANSWER)

    for seconds in range(6, 40, 2):
        bench.see(look(seconds, nozzle=205))

    assert _drops(bench) == [{"nozzle_c": 205, "before_c": 235}]


def test_a_drop_with_a_failed_look_after_every_good_one_alerts(bench: Bench) -> None:
    for step, nozzle in enumerate((235, 205, 175, 145, 115, 85)):
        bench.see(look(4 * step, nozzle=nozzle))
        bench.see(NO_ANSWER)

    assert _drops(bench) == [{"nozzle_c": 85, "before_c": 235}]


@pytest.mark.parametrize(("gap_s", "alerts"), [(30, 1), (31, 0)])
@pytest.mark.parametrize(
    "between",
    [
        None,
        NO_ANSWER,
        look(15, None),
        look(15, PrinterStatus.UNKNOWN),
        look(15, nozzle=None),
    ],
    ids=["no look", "failed look", "no status", "unknown status", "no nozzle value"],
)
def test_only_more_than_half_a_minute_without_a_reading_starts_the_minute_again(
    bench: Bench, between: PrinterObservation | Exception | None, gap_s: int, alerts: int
) -> None:
    bench.see(look(0, nozzle=235))

    if between is not None:
        bench.see(between)

    bench.see(look(gap_s, nozzle=205))
    assert len(_drops(bench)) == alerts

    # The check goes on with the readings after the gap.
    bench.see(look(gap_s + 10, nozzle=175))
    assert len(_drops(bench)) == 1


def test_a_reading_from_before_an_earlier_gap_in_the_minute_does_not_count(bench: Bench) -> None:
    for seconds, nozzle in ((0, 235), (35, 212), (45, 205)):
        bench.see(look(seconds, nozzle=nozzle))

    assert _drops(bench) == []


def test_an_open_alert_closes_after_a_minute_near_its_value_despite_failed_looks(
    bench: Bench,
) -> None:
    bench.see(look(0, nozzle=235))
    bench.see(look(10, nozzle=205))

    for seconds in range(20, 80, 10):
        bench.see(look(seconds, nozzle=230))
        bench.see(NO_ANSWER)

    (still_open,) = incidents_of(bench.factory, TEMPERATURE)
    assert still_open.resolved_at is None

    bench.see(look(80, nozzle=230))

    (closed,) = incidents_of(bench.factory, TEMPERATURE)
    assert closed.resolved_at is not None


def test_the_minutes_between_two_moments_of_a_recording_are_no_gap(recording: Bench) -> None:
    recording.see(look(0, nozzle=235))
    recording.see(look(300, nozzle=205))

    assert _drops(recording) == [{"nozzle_c": 205, "before_c": 235}]


def test_a_recorded_moment_without_a_status_is_a_gap(recording: Bench) -> None:
    recording.see(look(0, nozzle=235))
    recording.see(look(300, None))
    recording.see(look(310, nozzle=205))

    assert _drops(recording) == []


# ── The camera while the printer refuses its status ─────────────────────────────────────────────


def _see_at(
    bench: Bench, now: datetime, observation: PrinterObservation, frame: CameraFrame | None
) -> None:
    """A round at ``now``, which a repeated answer is older than."""
    bench.printer.next_look = observation
    bench.printer.next_frame = frame
    bench.clock_ahead = now - utc_now()
    bench.loop.run(bench.factory)


def _repeat_refusal(bench: Bench, *, with_pictures: bool) -> None:
    refusal = look(5, None)

    for seconds in range(5, 66, 5):
        frame = picture(seconds, f"picture {seconds}") if with_pictures else None
        _see_at(bench, START + timedelta(seconds=seconds), refusal, frame)


def test_pictures_during_a_repeated_refusal_count(bench: Bench) -> None:
    bench.see(look(0), picture(0, "first"))
    _repeat_refusal(bench, with_pictures=True)

    # One look without a picture, five seconds after the last good one.
    _see_at(bench, START + timedelta(seconds=70), look(70, None), None)

    assert incidents_of(bench.factory, CAMERA) == []


def test_a_repeated_answer_without_a_picture_opens_no_camera_alert(bench: Bench) -> None:
    """A printer that is not set up repeats its answer for ever, and never has a picture."""
    _repeat_refusal(bench, with_pictures=False)

    assert incidents_of(bench.factory, CAMERA) == []
