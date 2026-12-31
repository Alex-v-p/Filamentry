"""A known end survives a failed save (I425, m2); a removed printer is let go of (m9)."""

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from filamentry.alerts.contracts import AlertCategory
from filamentry.core.database import unit_of_work
from filamentry.printer import ingest, registry
from filamentry.printer.contracts import AttemptState, PrinterStatus
from filamentry.printer.models import Printer
from tests.test_printer_support import (
    Bench,
    Others,
    attempts_of,
    bench,
    incidents_of,
    look,
    others,
    printer_settings,
)

__all__ = ["bench", "others", "printer_settings"]

pytestmark = [pytest.mark.postgres, pytest.mark.usefixtures("printer_settings")]


class _Storage:
    """Fails as often as asked, and works normally after that."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.failures_left = 0
        self._apply = ingest.apply
        monkeypatch.setattr(ingest, "apply", self.apply)

    def apply(self, session: Session, *args: Any) -> None:
        self._apply(session, *args)

        if self.failures_left:
            self.failures_left -= 1
            raise RuntimeError("synthetic")


def _states(bench: Bench) -> list[str]:
    return [attempt.state for attempt in attempts_of(bench.factory)]


def test_an_end_that_could_not_be_stored_is_stored_in_the_next_round(
    bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = _Storage(monkeypatch)
    bench.see(look(0))
    storage.failures_left = 1

    bench.see(look(10, PrinterStatus.FINISHED))
    assert _states(bench) == [AttemptState.RUNNING]

    # By now the printer is idle and says nothing about the end any more.
    bench.see(look(20, PrinterStatus.IDLE))
    assert _states(bench) == [AttemptState.SUCCEEDED]


def test_an_end_that_can_never_be_stored_does_not_stop_the_watching(
    bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = _Storage(monkeypatch)
    bench.see(look(0))
    storage.failures_left = 5
    bench.see(look(10, PrinterStatus.FINISHED))

    for second in (12, 14, 16, 18):
        bench.see(look(second, PrinterStatus.IDLE))

    bench.see(look(20, PrinterStatus.IDLE))

    assert _states(bench) == [AttemptState.ENDED_UNKNOWN]


@pytest.mark.parametrize("was_let_go_before", [False, True])
def test_removing_a_printer_closes_its_outage_and_its_running_print(
    bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch, was_let_go_before: bool
) -> None:
    bench.see(look(0))
    bench.see(TimeoutError("synthetic"))
    bench.clock_ahead += timedelta(minutes=5)
    bench.see(TimeoutError("synthetic"))
    [outage] = incidents_of(bench.factory, AlertCategory.TELEMETRY_INTERRUPTED)
    assert outage.resolved_at is None

    if was_let_go_before:
        # As an earlier version left a removed printer: only marked as not configured.
        with unit_of_work(bench.factory) as session:
            session.execute(update(Printer).values(configured=False))

    monkeypatch.setattr(registry, "PROVIDERS", ())
    bench.loop.run(bench.factory)
    bench.loop.run(bench.factory)

    [outage] = incidents_of(bench.factory, AlertCategory.TELEMETRY_INTERRUPTED)
    assert outage.resolved_at is not None
    assert _states(bench) == [AttemptState.ENDED_UNKNOWN]
    assert len(incidents_of(bench.factory, AlertCategory.PRINT_ENDED_UNKNOWN)) == 1
