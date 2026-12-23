"""Changes from the printer are never mixed into another print, and no end of a print gets lost."""

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.settings import get_settings
from filamentry.printer.cc2_protocol import ProviderDataError
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import PrinterObservation, PrinterStatus
from filamentry.printer.models import Attempt
from filamentry.printer.observer import Observation
from tests.test_printer_cc2_support import (
    ACCESS_CODE,
    RESPONSE_TOPIC,
    SERIAL,
    STATUS_TOPIC,
    FakePrinter,
    fake_printer,
    job,
    machine,
    observer_of,
    printing,
)

__all__ = ["fake_printer"]

NEVER = 3600
OLD = 1
NEW = 2

IDLE = machine(1, progress=100)
PREPARING = machine(2, 1045, progress=0)
FINISHED = machine(2, 2077, progress=100)


def status_of(machine_status: dict[str, Any], print_number: int) -> dict[str, Any]:
    return printing(machine_status=machine_status, print_status=job(print_number))


def summary(seen: PrinterObservation) -> tuple[PrinterStatus | None, str | None]:
    return seen.status.value, seen.job.external_id if seen.job else None


# A new print


@pytest.mark.parametrize("named_at_idle", [OLD, 0])
@pytest.mark.parametrize(
    "first_push",
    [
        {"machine_status": {"status": 2, "sub_status": 1045}},
        {"machine_status": {"status": 2, "sub_status": 2077}},
        {"print_status": {"uuid": job(NEW)["uuid"]}},
    ],
)
def test_a_new_print_is_not_reported_before_a_full_status(
    fake_printer: FakePrinter, named_at_idle: int, first_push: dict[str, Any]
) -> None:
    fake_printer.results[1002] = status_of(IDLE, named_at_idle)
    observer = observer_of(fake_printer, cc2_refresh_s=NEVER)
    observer.observe()

    fake_printer.results[1002] = status_of(PREPARING, NEW)
    fake_printer.push(first_push)
    first = observer.observe()
    fake_printer.push({"print_status": job(NEW)})
    second = observer.observe()

    assert summary(first) == summary(second) == (PrinterStatus.PREPARING, job(NEW)["uuid"])
    assert first.progress_pct.value == 0


def test_a_restart_from_zero_is_not_reported_under_the_old_name(
    fake_printer: FakePrinter,
) -> None:
    observer = observer_of(fake_printer, cc2_refresh_s=NEVER)
    observer.observe()

    fake_printer.results[1002] = status_of(PREPARING, NEW)
    fake_printer.push({"machine_status": {"sub_status": 1045, "progress": 0}})

    assert summary(observer.observe()) == (PrinterStatus.PREPARING, job(NEW)["uuid"])


def test_a_new_print_during_a_question_is_asked_about_again(fake_printer: FakePrinter) -> None:
    fake_printer.results[1002] = status_of(IDLE, OLD)
    observer = observer_of(fake_printer)
    observer.observe()

    # The answer on its way is from before the change, so it does not count.
    fake_printer.pushes_before[1002] = {"machine_status": {"status": 2, "sub_status": 1045}}
    asked = fake_printer.methods().count(1002)
    observer.observe()

    assert fake_printer.methods().count(1002) == asked + 2


@pytest.mark.postgres
@pytest.mark.parametrize("named_at_idle", [OLD, 0])
def test_a_print_that_arrives_in_two_changes_is_one_attempt(
    session_factory: sessionmaker[Session],
    fake_printer: FakePrinter,
    monkeypatch: pytest.MonkeyPatch,
    named_at_idle: int,
) -> None:
    for name, value in {
        "CC2_ENABLED": "true",
        "CC2_HOST": "localhost",
        "CC2_ACCESS_CODE": ACCESS_CODE,
        "PRINTER_CC2_SERIAL": SERIAL,
        "PRINTER_CC2_MQTT_PORT": str(fake_printer.port),
        "PRINTER_CC2_CAMERA_PORT": "9",
        "PRINTER_CC2_REFRESH_S": str(NEVER),
    }.items():
        monkeypatch.setenv(f"FILAMENTRY_{name}", value)

    get_settings.cache_clear()
    get_printer_settings.cache_clear()
    fake_printer.results[1002] = status_of(IDLE, named_at_idle)
    loop = Observation()

    try:
        loop.run(session_factory)
        fake_printer.results[1002] = status_of(PREPARING, NEW)
        fake_printer.push({"machine_status": {"status": 2, "sub_status": 1045}})
        loop.run(session_factory)
        fake_printer.push({"print_status": job(NEW)})
        loop.run(session_factory)
    finally:
        loop.close()
        get_printer_settings.cache_clear()

    with session_factory() as session:
        (attempt,) = session.scalars(select(Attempt)).all()
        assert (attempt.state, attempt.label) == ("running", job(NEW)["filename"])


# The end of a print


def test_an_end_during_a_reconnect_is_not_given_to_the_print_before_the_gap(
    fake_printer: FakePrinter,
) -> None:
    fake_printer.results[1002] = status_of(machine(2, 2075), OLD)
    observer = observer_of(fake_printer)
    observer.observe()

    # The connection is lost, while the observer itself stays.
    fake_printer.results[1002] = {"error_code": 1009}
    with pytest.raises(ProviderDataError):
        observer.observe()

    fake_printer.results[1002] = status_of(machine(2, 2075, progress=3), NEW)
    fake_printer.pushes_before["register"] = {"machine_status": {"sub_status": 2077}}

    for _ in range(2):
        assert summary(observer.observe()) == (PrinterStatus.PRINTING, job(NEW)["uuid"])

    assert fake_printer.connections == 2


def test_an_end_just_before_an_idle_answer_is_reported_first(fake_printer: FakePrinter) -> None:
    fake_printer.results[1002] = status_of(machine(2, 2075), OLD)
    observer = observer_of(fake_printer)
    observer.observe()

    fake_printer.results[1002] = status_of(IDLE, OLD)
    fake_printer.pushes_before[1002] = {"machine_status": {"sub_status": 2077}}
    ended = observer.observe()
    afterwards = observer.observe()

    assert summary(ended) == (PrinterStatus.FINISHED, job(OLD)["uuid"])
    assert summary(afterwards) == (PrinterStatus.IDLE, None)
    assert afterwards.observed_at > ended.observed_at


def test_an_end_after_an_unknown_phase_still_belongs_to_the_print(
    fake_printer: FakePrinter,
) -> None:
    fake_printer.results[1002] = status_of(machine(2, 2075), OLD)
    observer = observer_of(fake_printer, cc2_refresh_s=NEVER)
    observer.observe()

    for change in ({"sub_status": 9999}, {"sub_status": 2077}, {"status": 1}):
        fake_printer.push({"machine_status": change})

    assert summary(observer.observe()) == (PrinterStatus.FINISHED, job(OLD)["uuid"])


def test_the_end_of_the_next_print_does_not_hide_an_earlier_end(
    fake_printer: FakePrinter,
) -> None:
    fake_printer.results[1002] = status_of(machine(2, 2075), OLD)
    observer = observer_of(fake_printer, cc2_refresh_s=NEVER)
    observer.observe()

    fake_printer.results[1002] = status_of(FINISHED, NEW)
    fake_printer.push({"machine_status": {"sub_status": 2077}})
    fake_printer.push({"print_status": job(NEW)})

    assert summary(observer.observe()) == (PrinterStatus.FINISHED, job(OLD)["uuid"])
    assert summary(observer.observe()) == (PrinterStatus.FINISHED, job(NEW)["uuid"])


# Unreadable messages


@pytest.mark.parametrize("topic", [STATUS_TOPIC, RESPONSE_TOPIC])
def test_an_unreadable_message_costs_neither_the_connection_nor_the_end_of_a_print(
    fake_printer: FakePrinter, topic: str
) -> None:
    observer = observer_of(fake_printer, cc2_refresh_s=NEVER)
    assert observer.observe().diagnostics == ()

    fake_printer.push({"machine_status": {"sub_status": 2077}})
    fake_printer.send(topic, b"not json")
    ended = observer.observe()
    observer.observe()

    assert ended.status.value is PrinterStatus.FINISHED
    assert ended.diagnostics
    assert fake_printer.connections == 1


def test_an_unreadable_answer_to_the_status_question_is_a_data_error(
    fake_printer: FakePrinter, monkeypatch: pytest.MonkeyPatch
) -> None:
    observer = observer_of(fake_printer)
    observer.observe()
    fake_printer.wait_until_quiet()
    fake_printer.results = {1002: {"error_code": 0}, 2005: None}
    send = fake_printer.send

    def garble(topic: str, message: Any, *, retain: bool = False) -> None:
        send(topic, b"not json", retain=retain)

    monkeypatch.setattr(fake_printer, "send", garble)

    with pytest.raises(ProviderDataError):
        observer.observe()
