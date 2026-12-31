"""The CC2 client can only look (A25): a fake broker records everything that leaves the app."""

import json
from enum import Enum
from typing import Any

import pytest

from filamentry.printer.cc2_link import _ObservingClient
from filamentry.printer.cc2_protocol import (
    CLIENT_ID,
    REGISTRATION_ID,
    Cc2Request,
    Topics,
    encode,
)
from filamentry.printer.contracts import ProviderDataError
from tests.test_printer_cc2_support import (
    ACCESS_CODE,
    REGISTER_TOPIC,
    REQUEST_TOPIC,
    SERIAL,
    FakePrinter,
    Published,
    fake_printer,
    observer_of,
)

__all__ = ["fake_printer"]

QUESTIONS = {1001, 1002, 2005}


def assert_only_looks(published: list[Published]) -> None:
    """Fails on anything but: register, PING, 1001, 1002 and 2005 without parameters."""
    for item in published:
        message = item.message
        # Delivered at most once, never kept by the broker.
        assert item.flags == 0

        if item.topic == REGISTER_TOPIC:
            assert message == {"client_id": CLIENT_ID, "request_id": REGISTRATION_ID}
            continue

        assert item.topic == REQUEST_TOPIC

        if message != {"type": "PING"}:
            assert message == {"id": message["id"], "method": message["method"], "params": {}}
            assert message["method"] in QUESTIONS


def test_a_whole_session_sends_only_listed_requests(fake_printer: FakePrinter) -> None:
    observer = observer_of(fake_printer)

    for _ in range(5):
        observer.observe()

    observer.close()

    assert_only_looks(fake_printer.published)
    assert fake_printer.published[0].topic == REGISTER_TOPIC
    assert {"type": "PING"} in [item.message for item in fake_printer.published]
    assert set(fake_printer.methods()) == QUESTIONS
    assert not fake_printer.has_will


def test_every_other_number_is_refused_before_it_is_encoded(
    fake_printer: FakePrinter,
) -> None:
    observer = observer_of(fake_printer)
    observer.observe()
    link = observer._link
    assert link is not None
    before = len(fake_printer.published)

    for value in range(10_000):
        if value not in QUESTIONS:
            with pytest.raises(ValueError, match="is not a valid Cc2Request"):
                Cc2Request(value)

        # A bare number is refused too, also a listed one.
        number: Any = value

        with pytest.raises(TypeError):
            link.ask(number)

    fake_printer.results[1002] = None

    with pytest.raises(Exception, match="in time"):
        observer.observe()

    # The printer has handled the later question, so nothing before it is still on its way.
    after = fake_printer.published[before:]
    assert_only_looks(after)
    assert {item.message.get("method") for item in after} <= {None, 1002, 2005}


def test_a_look_alike_is_refused() -> None:
    class Pretender(Enum):
        STOP = 1022
        STATUS = 1002

    for pretender in (*Pretender, "register", "PING", None, True, 1002.0):
        request: Any = pretender

        with pytest.raises(TypeError):
            encode(request, Topics(SERIAL), 1)


def test_the_list_is_complete_and_cannot_be_extended() -> None:
    assert {request.value for request in Cc2Request} == {"register", "PING", *QUESTIONS}

    with pytest.raises(TypeError):
        Enum("Longer", {"STOP": 1022}, type=Cc2Request)


def test_the_mqtt_library_cannot_be_used_to_go_around_the_list() -> None:
    client = _ObservingClient()

    with pytest.raises(PermissionError):
        client.publish(REQUEST_TOPIC, json.dumps({"id": 1, "method": 1022, "params": {}}))

    with pytest.raises(PermissionError):
        client.will_set(REQUEST_TOPIC, json.dumps({"id": 1, "method": 1022, "params": {}}))


@pytest.mark.parametrize("serial", ["", "+", "#", "A/api_register", "ABCD\n", "x" * 65])
def test_a_serial_number_cannot_change_the_topic(serial: str) -> None:
    with pytest.raises(ProviderDataError):
        Topics(serial)


def test_it_signs_in_with_the_configured_code_and_one_fixed_name(
    fake_printer: FakePrinter,
) -> None:
    for _ in range(2):
        observer = observer_of(fake_printer)
        observer.observe()
        observer.close()

    assert fake_printer.logins == [(CLIENT_ID, "elegoo", ACCESS_CODE)] * 2
    # ELEGOO's own programs use 1000 to 9999: never the same name as the slicer.
    assert not 1000 <= int(CLIENT_ID.removeprefix("1_PC_")) <= 9999
