"""Connecting to the CC2: off by default (A26), careful with its few places, silent on secrets."""

import logging
import socket
import time
from typing import Any, NoReturn

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.settings import Settings, get_settings
from filamentry.core.signals import SignalState
from filamentry.printer.cc2_link import _MAX_PACKET_BYTES
from filamentry.printer.config import PrinterSettings, get_printer_settings
from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.observer import Observation
from filamentry.printer.registry import configured_printers
from tests.test_printer_cc2_support import (
    ACCESS_CODE,
    RESPONSE_TOPIC,
    SERIAL,
    STATUS_TOPIC,
    FakePrinter,
    fake_printer,
    machine,
    observer_of,
    printing,
)

__all__ = ["fake_printer"]

HOST = "localhost"


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Records and refuses every outgoing connection of Python code. PostgreSQL uses libpq."""
    attempts: list[Any] = []

    def refuse(connection: socket.socket, address: Any) -> NoReturn:
        attempts.append(address)
        raise AssertionError("An outgoing connection was opened.")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)

    return attempts


def switch_on(monkeypatch: pytest.MonkeyPatch, printer: FakePrinter) -> None:
    for name, value in {
        "CC2_ENABLED": "true",
        "CC2_HOST": HOST,
        "CC2_ACCESS_CODE": ACCESS_CODE,
        "PRINTER_CC2_SERIAL": SERIAL,
        "PRINTER_CC2_MQTT_PORT": str(printer.port),
        "PRINTER_CC2_CAMERA_PORT": "9",
        "PRINTER_CC2_REFRESH_S": "0.0001",
        "PRINTER_HTTP_TIMEOUT_S": "1",
    }.items():
        monkeypatch.setenv(f"FILAMENTRY_{name}", value)

    get_settings.cache_clear()
    get_printer_settings.cache_clear()


@pytest.fixture(autouse=True)
def fresh_printer_settings() -> Any:
    get_printer_settings.cache_clear()
    yield
    get_printer_settings.cache_clear()


# Off, and not set up


@pytest.mark.postgres
def test_the_default_installation_opens_no_connection(
    session_factory: sessionmaker[Session], no_network: list[Any]
) -> None:
    loop = Observation()
    loop.run(session_factory)
    loop.run(session_factory)

    with session_factory() as session:
        assert session.scalars(select(Printer)).all() == []

    assert no_network == []


def test_an_address_and_code_alone_do_not_switch_it_on() -> None:
    settings = Settings(cc2_host=HOST, cc2_access_code=ACCESS_CODE)

    assert configured_printers(settings, PrinterSettings()) == []


@pytest.mark.parametrize(
    ("host", "code"),
    [
        (None, ACCESS_CODE),
        (HOST, None),
        (HOST, ""),
        (None, None),
        ("http://localhost", ACCESS_CODE),
        ("user@localhost", ACCESS_CODE),
        ("localhost:1883", ACCESS_CODE),
        ("localhost/path", ACCESS_CODE),
    ],
)
def test_without_an_address_or_code_it_says_not_set_up(
    host: str | None, code: str | None, no_network: list[Any]
) -> None:
    settings = Settings(cc2_enabled=True, cc2_host=host, cc2_access_code=code)
    (spec,) = configured_printers(settings, PrinterSettings())
    observer = spec.connect({})
    seen = observer.observe()

    assert seen.status.state is SignalState.UNAVAILABLE
    assert seen.diagnostics[0].startswith("Not set up")
    assert observer.fetch_frame() is None
    assert observer.observe().observation_key == seen.observation_key
    assert no_network == []


def test_not_set_up_is_news_again_in_a_later_run() -> None:
    (spec,) = configured_printers(Settings(cc2_enabled=True), PrinterSettings())

    # The stored history keeps each key, and the printer may have worked between the two runs.
    first, later = (spec.connect({}).observe() for _ in range(2))

    assert later.observation_key != first.observation_key
    assert later.observed_at > first.observed_at


def test_it_is_labelled_unverified() -> None:
    (spec,) = configured_printers(Settings(cc2_enabled=True), PrinterSettings())

    assert not spec.description.verified_hardware
    assert not spec.description.simulated
    assert "supported" not in spec.description.capabilities.values()


# Refused and lost connections


@pytest.mark.parametrize(
    ("connect_code", "registration", "state"),
    [
        (4, "ok", SignalState.PERMISSION_DENIED),
        (5, "ok", SignalState.PERMISSION_DENIED),
        (3, "ok", SignalState.UNAVAILABLE),
        (0, "too many clients", SignalState.UNAVAILABLE),
        (0, "fail", SignalState.UNAVAILABLE),
    ],
)
def test_a_refusal_is_named_and_not_repeated_at_once(
    fake_printer: FakePrinter, connect_code: int, registration: str, state: SignalState
) -> None:
    fake_printer.connect_code = connect_code
    fake_printer.registration = registration
    observer = observer_of(fake_printer, poll_s=60)

    seen = observer.observe()
    again = observer.observe()

    assert (seen.status.state, seen.status.value) == (state, None)
    assert again.observation_key == seen.observation_key
    assert fake_printer.connections == 1
    # It never asked for more than the registration.
    assert fake_printer.methods() == []


def test_it_waits_longer_after_each_refusal_up_to_a_limit(
    fake_printer: FakePrinter, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_printer.connect_code = 5
    observer = observer_of(fake_printer, poll_s=1, max_retry_s=5)
    waits = []

    for _ in range(4):
        observer._try_again_at = 0
        observer.observe()
        waits.append(round(observer._try_again_at - time.monotonic()))

    assert waits == [2, 4, 5, 5]


def test_it_recovers_after_a_refusal(fake_printer: FakePrinter) -> None:
    fake_printer.registration = "too many clients"
    observer = observer_of(fake_printer)
    observer.observe()
    fake_printer.registration = "ok"
    observer._try_again_at = 0

    assert observer.observe().status.value is PrinterStatus.PRINTING


def test_a_silent_printer_ends_in_a_timeout_and_frees_its_place(
    fake_printer: FakePrinter,
) -> None:
    fake_printer.results[1002] = None
    observer = observer_of(fake_printer)
    started = time.monotonic()

    with pytest.raises(httpx.TimeoutException):
        observer.observe()

    assert time.monotonic() - started < 3
    assert observer._link is None


def test_an_unreachable_printer_is_a_connection_error_without_its_address() -> None:
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]

    with pytest.raises(httpx.HTTPError) as failure:
        observer_of(FakePrinter(port=port)).observe()

    assert "127.0.0.1" not in str(failure.value)
    assert failure.value.__suppress_context__


def test_a_message_that_is_too_large_is_refused_when_it_is_announced(
    fake_printer: FakePrinter,
) -> None:
    observer = observer_of(fake_printer)
    observer.observe()
    size = _MAX_PACKET_BYTES * 4
    # Only the header of a huge message, and a little of its body.
    digits = [size & 127 | 128, size >> 7 & 127 | 128, size >> 14 & 127 | 128, size >> 21]
    fake_printer.send_raw(bytes([0x30, *digits]) + b"\x00" * 100)

    with pytest.raises(httpx.TransportError):
        observer.observe()


def test_answers_to_other_questions_and_old_messages_are_ignored(
    fake_printer: FakePrinter,
) -> None:
    observer = observer_of(fake_printer, cc2_refresh_s=3600)
    before = observer.observe()
    idle = printing(machine_status=machine(1))
    fake_printer.send(RESPONSE_TOPIC, {"id": 9999, "method": 1002, "result": idle})
    fake_printer.send(STATUS_TOPIC, {"id": 1, "method": 6000, "result": idle}, retain=True)
    fake_printer.send("elegoo/OTHER0001/api_status", {"id": 1, "method": 6000, "result": idle})

    assert observer.observe().observation_key == before.observation_key


def test_the_serial_number_is_learned_by_listening(fake_printer: FakePrinter) -> None:
    fake_printer.announces = [("elegoo/a$b/api_status", False), (STATUS_TOPIC, True)]

    seen = observer_of(fake_printer, serial=None).observe()

    assert seen.status.value is PrinterStatus.PRINTING


def test_without_a_serial_number_nothing_is_sent(fake_printer: FakePrinter) -> None:
    seen = observer_of(fake_printer, serial=None).observe()

    assert seen.status.state is SignalState.UNAVAILABLE
    assert "serial number" in seen.diagnostics[0]
    assert fake_printer.published == []


# Through the observation loop


@pytest.mark.postgres
def test_a_print_is_followed_from_start_to_end_over_one_connection(
    session_factory: sessionmaker[Session],
    fake_printer: FakePrinter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    switch_on(monkeypatch, fake_printer)
    loop = Observation()
    loop.run(session_factory)
    loop.run(session_factory)
    fake_printer.results[1002] = printing(machine_status=machine(2, 2077, progress=100))
    loop.run(session_factory)
    loop.run(session_factory)
    loop.close()

    with session_factory() as session:
        (attempt,) = session.scalars(select(Attempt)).all()
        assert (attempt.state, attempt.simulated) == ("succeeded", False)

    # The unreachable camera did not cost the connection.
    assert fake_printer.connections == 1


@pytest.mark.postgres
def test_pausing_frees_the_place_and_nothing_leaks(
    session_factory: sessionmaker[Session],
    client: TestClient,
    fake_printer: FakePrinter,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    switch_on(monkeypatch, fake_printer)
    loop = Observation()
    loop.run(session_factory)
    (printer,) = client.get("/api/v1/printer/printers").json()["items"]
    detail = client.get(f"/api/v1/printer/printers/{printer['id']}").text

    with session_factory.begin() as session:
        session.scalars(select(Printer)).one().paused = True

    published = len(fake_printer.published)
    loop.run(session_factory)
    loop.run(session_factory)
    deadline = time.monotonic() + 2

    while not fake_printer.goodbyes and time.monotonic() < deadline:
        time.sleep(0.01)

    assert fake_printer.goodbyes == 1
    assert (fake_printer.connections, len(fake_printer.published)) == (1, published)
    assert printer["status"]["value"] == "printing"

    for secret in (HOST, ACCESS_CODE, SERIAL):
        assert secret not in detail + caplog.text


@pytest.mark.postgres
def test_a_wrong_code_shows_as_no_permission(
    session_factory: sessionmaker[Session],
    client: TestClient,
    fake_printer: FakePrinter,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_printer.connect_code = 5
    switch_on(monkeypatch, fake_printer)
    Observation().run(session_factory)
    (printer,) = client.get("/api/v1/printer/printers").json()["items"]

    assert printer["status"]["state"] == "permission_denied"
