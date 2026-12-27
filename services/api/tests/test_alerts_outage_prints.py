"""What a camera outage says about printing: only what is known (D7, "Must not change")."""

import httpx
import pytest

from filamentry.alerts.contracts import AlertCategory
from filamentry.alerts.models import Incident
from filamentry.printer.contracts import PrinterStatus
from tests.test_printer_support import (
    Bench,
    Others,
    bench,
    incidents_of,
    look,
    others,
    picture,
    printer_settings,
)

pytestmark = [pytest.mark.postgres, pytest.mark.usefixtures("others")]
__all__ = ["Others", "bench", "others", "printer_settings"]

IDLE = PrinterStatus.IDLE
PRINTING = PrinterStatus.PRINTING
FINISHED = PrinterStatus.FINISHED
UNKNOWN = PrinterStatus.UNKNOWN


def _with_picture(bench: Bench, seconds: int, status: PrinterStatus | None) -> None:
    bench.see(look(seconds, status), picture(seconds, f"picture {seconds}"))


def _without_picture(
    bench: Bench, first: int, last: int, status: PrinterStatus | None, *, progress: float = 10
) -> None:
    for seconds in range(first, last + 1, 20):
        bench.see(look(seconds, status, progress=progress))


def _camera_alert(bench: Bench) -> Incident:
    [incident] = incidents_of(bench.factory, AlertCategory.CAMERA_INTERRUPTED)

    return incident


def _camera_is_back(bench: Bench, seconds: int, status: PrinterStatus) -> None:
    for later in range(0, 81, 20):
        _with_picture(bench, seconds + later, status)


def test_nothing_was_printing_when_the_printer_said_so_all_the_time(bench: Bench) -> None:
    _with_picture(bench, 0, IDLE)
    _without_picture(bench, 20, 200, IDLE)
    _camera_is_back(bench, 220, IDLE)

    closed = _camera_alert(bench)
    assert closed.resolved_at is not None
    assert closed.detail.endswith("Nothing was printing.")


def test_a_print_that_starts_during_the_outage_was_not_checked(bench: Bench) -> None:
    _with_picture(bench, 0, IDLE)
    _without_picture(bench, 20, 100, IDLE)
    assert _camera_alert(bench).attempt_id is None
    assert "checked" not in _camera_alert(bench).detail

    _without_picture(bench, 120, 200, PRINTING)
    assert _camera_alert(bench).detail.endswith("The print isn't checked now.")

    _camera_is_back(bench, 220, PRINTING)

    closed = _camera_alert(bench)
    assert closed.resolved_at is not None
    assert closed.detail.endswith("The print wasn't checked in that time.")


def test_a_print_that_began_and_ended_within_the_outage_counts_too(bench: Bench) -> None:
    _with_picture(bench, 0, IDLE)
    _without_picture(bench, 20, 100, IDLE)
    _without_picture(bench, 120, 160, PRINTING)
    _without_picture(bench, 180, 200, FINISHED)
    assert "isn't checked now" not in _camera_alert(bench).detail

    _camera_is_back(bench, 220, IDLE)
    assert _camera_alert(bench).detail.endswith("The print wasn't checked in that time.")


def test_without_a_status_nobody_knows_whether_it_printed(bench: Bench) -> None:
    _with_picture(bench, 0, IDLE)
    _without_picture(bench, 20, 40, IDLE)

    for seconds in range(60, 201, 20):
        bench.see(look(seconds, None))

    _camera_is_back(bench, 220, IDLE)

    closed = _camera_alert(bench)
    assert closed.resolved_at is not None
    assert closed.detail.endswith("Whether something was printing is unknown.")


def test_a_status_the_app_does_not_know_may_have_been_a_print(bench: Bench) -> None:
    _with_picture(bench, 0, IDLE)
    _without_picture(bench, 20, 100, IDLE)
    _without_picture(bench, 120, 160, UNKNOWN)
    _without_picture(bench, 180, 200, IDLE)
    _camera_is_back(bench, 220, IDLE)

    closed = _camera_alert(bench)
    assert closed.resolved_at is not None
    assert closed.detail.endswith("Whether something was printing is unknown.")


def test_an_unknown_status_from_before_the_outage_still_held_when_it_began(bench: Bench) -> None:
    _with_picture(bench, 0, IDLE)
    _with_picture(bench, 20, UNKNOWN)
    _without_picture(bench, 40, 200, IDLE)
    _camera_is_back(bench, 220, IDLE)

    assert _camera_alert(bench).detail.endswith("Whether something was printing is unknown.")


def test_an_unknown_status_that_was_over_before_the_outage_says_nothing(bench: Bench) -> None:
    _with_picture(bench, 0, UNKNOWN)
    _with_picture(bench, 20, IDLE)
    _without_picture(bench, 40, 200, IDLE)
    _camera_is_back(bench, 220, IDLE)

    assert _camera_alert(bench).detail.endswith("Nothing was printing.")


def test_one_missed_status_leaves_the_last_one_standing(bench: Bench) -> None:
    _with_picture(bench, 0, IDLE)
    _without_picture(bench, 20, 100, IDLE)
    bench.see(look(110, None))
    _without_picture(bench, 120, 200, IDLE)
    _camera_is_back(bench, 220, IDLE)

    assert _camera_alert(bench).detail.endswith("Nothing was printing.")


def test_a_printer_that_never_gave_a_status_is_not_called_idle(bench: Bench) -> None:
    for seconds in range(0, 101, 20):
        bench.see(look(seconds, None))

    bench.see(httpx.ConnectError("synthetic"))
    _camera_is_back(bench, 220, IDLE)

    assert _camera_alert(bench).detail.endswith("Whether something was printing is unknown.")


def test_what_an_earlier_period_said_stays_after_a_second_one(bench: Bench) -> None:
    _with_picture(bench, 0, IDLE)
    _without_picture(bench, 20, 100, IDLE)
    _without_picture(bench, 120, 160, PRINTING)
    _with_picture(bench, 180, FINISHED)
    _without_picture(bench, 200, 320, IDLE)
    _camera_is_back(bench, 340, IDLE)

    closed = _camera_alert(bench)
    assert closed.title == "No camera picture, twice"
    assert closed.detail.endswith("The print wasn't checked in that time.")
