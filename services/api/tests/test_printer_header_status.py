"""The facts behind the printer status in the header (C30), and a pause that ends by itself."""

from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.alerts import inbox
from filamentry.alerts.models import Incident
from filamentry.core.clock import utc_now
from filamentry.core.settings import get_settings
from filamentry.printer import header_status
from filamentry.printer.contracts import AttemptOrigin, AttemptState, PrinterStatus
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.schemas import HeaderResult, HeaderState, HeaderStatus
from tests.test_printer_support import (
    START,
    Bench,
    Others,
    bench,
    look,
    others,
    printer_settings,
)

__all__ = ["bench", "others", "printer_settings"]

pytestmark = pytest.mark.postgres

URL = "/api/v1/printer"


@pytest.fixture(autouse=True)
def own_printer(monkeypatch: pytest.MonkeyPatch, bench: Bench, others: Others) -> None:
    """The scripted printer is the owner's own."""
    monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")
    get_settings.cache_clear()


def status_of(bench: Bench) -> HeaderStatus:
    with bench.factory() as session:
        status = header_status.current(session)

    assert status is not None

    return status


def test_without_a_printer_there_is_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FILAMENTRY_CC2_ENABLED")
    get_settings.cache_clear()

    answer = client.get(f"{URL}/status")

    assert (answer.status_code, answer.json()) == (200, None)


def test_before_the_first_look_it_is_connecting(bench: Bench) -> None:
    status = status_of(bench)

    assert (status.printer_id, status.last_status_at) == (None, None)
    assert status.has_free_connection


def test_a_running_print(bench: Bench) -> None:
    bench.see(look(0, progress=24, remaining=2700, label="Two-tone label"))
    status = status_of(bench)

    assert (status.state, status.progress_pct) == (HeaderState.PRINTING, 24)
    assert (status.print_name, status.finish_at) == (
        "Two-tone label",
        START + timedelta(seconds=2700),
    )
    assert (status.last_status_at, status.is_outdated) == (START, False)


def test_what_is_unknown_stays_unknown(bench: Bench) -> None:
    bench.see(look(0, progress=None, remaining=None, label=None))
    status = status_of(bench)

    assert (status.progress_pct, status.finish_at, status.print_name) == (None, None, None)


@pytest.mark.parametrize(
    ("reported", "state"),
    [
        (PrinterStatus.PREPARING, HeaderState.PREPARING),
        (PrinterStatus.PAUSED, HeaderState.PAUSED),
        (PrinterStatus.UNKNOWN, HeaderState.UNRECOGNISED),
        (PrinterStatus.IDLE, HeaderState.IDLE),
    ],
)
def test_the_states_of_the_table(bench: Bench, reported: PrinterStatus, state: HeaderState) -> None:
    bench.see(look(0, reported))

    assert status_of(bench).state is state


def test_after_30_s_without_a_status_only_the_last_time_is_left(bench: Bench) -> None:
    bench.see(look(0, progress=24, remaining=60))
    bench.clock_ahead += timedelta(seconds=31)
    status = status_of(bench)

    assert (status.is_outdated, status.last_status_at) == (True, START)
    assert (status.progress_pct, status.finish_at) == (None, None)


def test_no_free_connection_is_told_apart(bench: Bench) -> None:
    refused = look(0, None).model_copy(
        update={
            "diagnostics": (
                "All connection places of the printer are in use. The app tries again later.",
            )
        }
    )
    bench.see(refused)

    assert not status_of(bench).has_free_connection


@pytest.mark.parametrize(
    ("reported", "result"),
    [
        (PrinterStatus.FINISHED, HeaderResult.FINISHED),
        (PrinterStatus.CANCELLED, HeaderResult.CANCELLED),
        (PrinterStatus.FAILED, HeaderResult.FAILED),
    ],
)
def test_the_last_print_and_how_it_ended(
    bench: Bench, reported: PrinterStatus, result: HeaderResult
) -> None:
    bench.see(look(0))
    bench.see(look(10, reported))
    last = status_of(bench).last_print

    assert last is not None
    assert (last.result, last.name, last.end_seen) == (result, "Bracket", True)
    assert last.first_after_at == START + timedelta(seconds=10)


def test_an_end_that_nobody_saw_lies_between_two_moments(bench: Bench) -> None:
    bench.see(look(0))
    bench.see(look(600, PrinterStatus.IDLE))
    last = status_of(bench).last_print

    assert last is not None
    assert (last.result, last.end_seen) == (HeaderResult.UNKNOWN, False)
    assert (last.last_printing_at, last.first_after_at) == (
        START,
        START + timedelta(seconds=600),
    )


def test_a_failure_stays_until_its_alert_is_handled(bench: Bench) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.FAILED))
    last = status_of(bench).last_print
    assert last is not None and not last.alert_handled

    with bench.factory.begin() as session:
        incident = session.scalars(
            select(Incident).where(Incident.category == "printer_failure")
        ).one()
        inbox.set_seen(session, OWNER, incident.id, seen=True, shown_new_since=utc_now())

    last = status_of(bench).last_print
    assert last is not None and last.alert_handled


def test_a_failure_without_a_record_never_reads_as_idle(bench: Bench) -> None:
    bench.see(look(0, PrinterStatus.FAILED))
    last = status_of(bench).last_print

    assert last is not None
    assert (last.result, last.end_seen, last.alert_handled) == (HeaderResult.FAILED, False, False)


def test_imported_history_and_an_end_on_another_clock_are_no_news(bench: Bench) -> None:
    bench.see(look(0, PrinterStatus.IDLE))

    with bench.factory.begin() as session:
        printer = session.scalars(select(Printer)).one()

        for origin, hours in ((AttemptOrigin.IMPORTED, -1), (AttemptOrigin.MANUAL, 5)):
            session.add(
                Attempt(
                    printer_id=printer.id,
                    origin=origin,
                    state=AttemptState.SUCCEEDED,
                    ended_by=START + timedelta(hours=hours),
                    usage_lines=[],
                )
            )

    assert status_of(bench).last_print is None


# --- Pausing ------------------------------------------------------------------------------------


def pause(client: TestClient, bench: Bench, **body: Any) -> Any:
    with bench.factory() as session:
        printer_id = session.scalars(select(Printer.id)).one()

    return client.put(f"{URL}/printers/{printer_id}/monitoring", json=body)


def test_a_pause_with_an_end_goes_on_by_itself(
    client: TestClient, bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.see(look(0))
    until = utc_now() + timedelta(hours=1)
    assert pause(client, bench, paused=True, paused_until=until.isoformat()).status_code == 200

    status = status_of(bench)
    assert (status.watching_paused, status.watching_paused_until) == (True, until)
    bench.see(look(10, progress=50))
    assert status_of(bench).last_status_at == START

    monkeypatch.setattr("filamentry.printer.models.utc_now", lambda: until)
    bench.see(look(20, progress=60))

    status = status_of(bench)
    assert (status.watching_paused, status.watching_paused_until) == (False, None)
    assert status.last_status_at == START + timedelta(seconds=20)


def test_another_end_changes_the_pause_and_the_same_one_changes_nothing(
    client: TestClient, bench: Bench, session_factory: sessionmaker[Session]
) -> None:
    bench.see(look(0))
    until = (utc_now() + timedelta(hours=1)).isoformat()

    for body in ({}, {"paused_until": until}, {"paused_until": until}, {}):
        assert pause(client, bench, paused=True, **body).json()["monitoring_paused"]

    assert status_of(bench).watching_paused_until is None

    with session_factory() as session:
        entries = session.scalars(
            select(ActivityRecord).where(ActivityRecord.action == "printer.monitoring_paused")
        ).all()

    assert len(entries) == 3


@pytest.mark.parametrize(
    "body",
    [
        {"paused": True, "paused_until": "2020-01-01T00:00:00Z"},
        {"paused": False, "paused_until": "2999-01-01T00:00:00Z"},
    ],
)
def test_an_end_must_be_ahead_and_belong_to_a_pause(
    client: TestClient, bench: Bench, body: dict[str, Any]
) -> None:
    bench.see(look(0))

    assert pause(client, bench, **body).status_code == 422
