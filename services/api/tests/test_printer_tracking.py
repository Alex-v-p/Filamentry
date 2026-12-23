"""Observed jobs and attempts: identity, gaps, outages and failures (H45, H46, H50)."""

import logging
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts.contracts import AlertCategory
from filamentry.printer import registry
from filamentry.printer.contracts import AttemptState, PrinterObserver, PrinterStatus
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

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]


def _states(factory: sessionmaker[Session]) -> list[str]:
    return [attempt.state for attempt in attempts_of(factory)]


def test_pause_and_gap_keep_one_attempt_until_the_printer_reports_the_end(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0, progress=2))
    bench.see(look(10, PrinterStatus.PAUSED, progress=20))
    bench.see(look(200, None))
    bench.see(look(400, PrinterStatus.FINISHED, progress=100))

    (attempt,) = attempts_of(bench.factory)
    assert attempt.state == AttemptState.SUCCEEDED
    assert (attempt.ended_after, attempt.ended_by) == (
        look(10).observed_at,
        look(400).observed_at,
    )


def test_an_end_that_was_not_seen_stays_unknown(bench: Bench, others: Others) -> None:
    bench.see(look(0))
    bench.see(look(300, None))
    bench.see(look(900, PrinterStatus.IDLE, progress=None))

    (attempt,) = attempts_of(bench.factory)
    assert attempt.state == AttemptState.ENDED_UNKNOWN
    assert attempt.elapsed_s is None
    assert (attempt.ended_after, attempt.ended_by) == (look(0).observed_at, look(900).observed_at)


def test_a_cancelled_print_is_not_a_failed_one(bench: Bench, others: Others) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.CANCELLED))

    assert _states(bench.factory) == [AttemptState.CANCELLED]
    assert incidents_of(bench.factory, AlertCategory.PRINTER_FAILURE) == []


@pytest.mark.parametrize("status", [PrinterStatus.FINISHED, PrinterStatus.UNKNOWN])
def test_nothing_is_invented_for_a_print_never_seen(
    bench: Bench, others: Others, status: PrinterStatus
) -> None:
    bench.see(look(0, status))

    assert attempts_of(bench.factory) == []


def test_repeats_and_late_observations_change_nothing(bench: Bench, others: Others) -> None:
    bench.see(look(100))
    bench.see(look(100))
    bench.see(look(50, PrinterStatus.FAILED))

    assert _states(bench.factory) == [AttemptState.RUNNING]


def test_a_following_job_without_idle_ends_the_first_as_unknown(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0, job="a", progress=50))
    bench.see(look(10, job="b", progress=1))

    assert _states(bench.factory) == [AttemptState.ENDED_UNKNOWN, AttemptState.RUNNING]


def test_a_job_without_id_that_starts_again_is_a_possible_duplicate(
    bench: Bench, others: Others
) -> None:
    bench.see(look(0, job=None, progress=30, remaining=2500))
    bench.see(look(10, job=None, progress=31, remaining=2490))
    bench.see(look(20, job=None, progress=0.5, remaining=3590))

    first, second = attempts_of(bench.factory)
    assert not first.possible_duplicate and first.joined_late
    assert second.possible_duplicate and second.state == AttemptState.RUNNING


def test_one_open_incident_per_outage_until_good_data_returns(bench: Bench, others: Others) -> None:
    bench.see(look(0))

    for seconds in (60, 130, 140):
        bench.see(look(seconds, None))

    # A short return does not end the outage.
    bench.see(look(150))
    bench.see(look(160, None))
    (incident,) = incidents_of(bench.factory, AlertCategory.TELEMETRY_INTERRUPTED)
    assert incident.resolved_at is None

    bench.see(look(170))
    bench.see(look(235))
    (incident,) = incidents_of(bench.factory, AlertCategory.TELEMETRY_INTERRUPTED)
    assert incident.resolved_at == look(235).observed_at
    assert _states(bench.factory) == [AttemptState.RUNNING]


def test_a_failed_connection_names_no_address(
    bench: Bench, others: Others, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    bench.see(httpx.ConnectError("refused by http://10.0.0.7/?code=SECRET"))

    with bench.factory() as session:
        printer = session.scalars(select(Printer)).one()

    assert printer.last_error == "The printer could not be reached."
    assert "SECRET" not in caplog.text + str(printer.diagnostics)

    bench.see(look(0))

    with bench.factory() as session:
        assert session.scalars(select(Printer)).one().reconnect_count == 1


def test_a_provider_that_cannot_connect_is_reported_without_its_text(
    session_factory: sessionmaker[Session],
    bench: Bench,
    others: Others,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(state: dict[str, Any]) -> PrinterObserver:
        raise httpx.InvalidURL("http://10.0.0.7:bad")

    spec = registry.PrinterSpec("broken", bench.printer.describe(), refuse)
    monkeypatch.setattr(registry, "PROVIDERS", (lambda *_: [spec],))
    bench.loop.run(session_factory)

    with session_factory() as session:
        printer = session.scalars(select(Printer)).one()

    assert printer.last_error == "Observing the printer failed."
