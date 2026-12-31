"""An own printer that is no longer watched (D7): what its open alerts say afterwards."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from filamentry.activity.contracts import OWNER
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, VisitForecast
from filamentry.printer import registry
from filamentry.printer import service as printers
from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.models import Printer
from tests.test_printer_support import (
    Bench,
    Others,
    bench,
    follow_the_demo,
    incidents_of,
    look,
    others,
    printer_settings,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]

# The finish moved by more than ten minutes, the nozzle dropped and the printer waits.
_WHILE_PRINTING = (
    AlertCategory.FINISH_SHIFTED,
    AlertCategory.TEMPERATURE,
    AlertCategory.NEEDS_ATTENTION,
)


@pytest.fixture(autouse=True)
def other_modules(others: Others) -> Others:
    return others


def _print_with_every_problem(bench: Bench) -> None:
    bench.see(look(0, nozzle=230, remaining=3600))
    bench.see(look(10, nozzle=190, remaining=4600))
    bench.see(look(20, PrinterStatus.PAUSED, nozzle=190))


def _remove_the_printer(bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "PROVIDERS", ())
    bench.loop.run(bench.factory)
    bench.loop.run(bench.factory)


def _closing(bench: Bench, category: AlertCategory) -> str | None:
    [alert] = incidents_of(bench.factory, category)
    assert alert.resolved_at is not None

    return alert.closed_by


def test_the_alerts_of_a_running_print_close_as_no_longer_watched(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    _print_with_every_problem(bench)

    _remove_the_printer(bench, monkeypatch)

    for category in _WHILE_PRINTING:
        assert _closing(bench, category) == "no_longer_watched"


def test_an_open_outage_closes_as_no_longer_watched(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.see(look(0))
    bench.see(look(200, None))

    _remove_the_printer(bench, monkeypatch)

    assert _closing(bench, AlertCategory.TELEMETRY_INTERRUPTED) == "no_longer_watched"


def test_a_finish_alert_that_stayed_through_a_pause_closes_when_the_printer_leaves(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    _print_with_every_problem(bench)

    with bench.factory.begin() as session:
        printer_id = session.scalars(select(Printer.id)).one()
        printers.set_monitoring(session, OWNER, printer_id, paused=True)

    _remove_the_printer(bench, monkeypatch)

    assert _closing(bench, AlertCategory.FINISH_SHIFTED) == "no_longer_watched"
    # What the pause closed stays closed by the pause.
    assert _closing(bench, AlertCategory.TEMPERATURE) == "monitoring_paused"


def test_a_visit_that_left_its_window_closes_when_the_printer_leaves(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.see(look(0))
    window_start = datetime(2026, 3, 2, 18, tzinfo=UTC)

    with bench.factory.begin() as session:
        forecast = VisitForecast(
            visit_key="evening",
            window_start_at=window_start,
            window_end_at=window_start + timedelta(hours=1),
            needed_at=window_start + timedelta(hours=3),
            observed_at=window_start - timedelta(hours=2),
            printer_id=session.scalars(select(Printer.id)).one(),
        )
        alerts.report_visit(session, forecast)

    _remove_the_printer(bench, monkeypatch)

    assert _closing(bench, AlertCategory.VISIT_MOVED) == "no_longer_watched"


def test_alerts_of_a_demo_printer_do_not_say_no_longer_watched(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    follow_the_demo(bench, monkeypatch)
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.PAUSED))

    _remove_the_printer(bench, monkeypatch)

    assert _closing(bench, AlertCategory.NEEDS_ATTENTION) != "no_longer_watched"
