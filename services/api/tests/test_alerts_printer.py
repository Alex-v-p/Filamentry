"""What the printer's readings raise and close: temperature, pause and print ends (I134)."""

import pytest

from filamentry.alerts.contracts import AlertCategory
from filamentry.printer.contracts import PrinterStatus
from tests.test_printer_support import (
    Bench,
    Others,
    bench,
    incidents_of,
    look,
    others,
    printer_settings,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]


def test_a_nozzle_back_near_its_value_closes_after_a_while(bench: Bench, others: Others) -> None:
    for seconds, nozzle in ((0, 230), (10, 200), (20, 228), (50, 229)):
        bench.see(look(seconds, nozzle=nozzle))

    (still_open,) = incidents_of(bench.factory, AlertCategory.TEMPERATURE)
    assert still_open.resolved_at is None

    bench.see(look(90, nozzle=229))

    (closed,) = incidents_of(bench.factory, AlertCategory.TEMPERATURE)
    assert closed.resolved_at is not None


def test_a_pause_is_one_alert_that_closes_when_printing_resumes(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.PAUSED))
    bench.see(look(20, PrinterStatus.PAUSED))

    (paused,) = incidents_of(bench.factory, AlertCategory.NEEDS_ATTENTION)
    assert paused.resolved_at is None

    bench.see(look(30))

    (resumed,) = incidents_of(bench.factory, AlertCategory.NEEDS_ATTENTION)
    assert resumed.resolved_at is not None


@pytest.mark.parametrize(
    ("end", "category", "is_new"),
    [
        (PrinterStatus.IDLE, AlertCategory.PRINT_ENDED_UNKNOWN, True),
        (PrinterStatus.CANCELLED, AlertCategory.PRINT_CANCELLED, False),
    ],
)
def test_every_end_leaves_an_alert_and_a_cancel_is_not_a_failure(
    bench: Bench, others: Others, end: PrinterStatus, category: AlertCategory, is_new: bool
) -> None:
    bench.see(look(0))
    bench.see(look(10, end))

    (ended,) = incidents_of(bench.factory, category)
    assert (ended.handled_at is None) is is_new
    assert incidents_of(bench.factory, AlertCategory.PRINTER_FAILURE) == []
