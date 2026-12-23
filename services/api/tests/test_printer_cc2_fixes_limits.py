"""Neither the camera nor the MQTT connection can hold the worker or fill its memory (I406)."""

import socket
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import pytest

from filamentry.printer.cc2_camera import fetch_picture
from filamentry.printer.cc2_link import LinkError
from tests.test_printer_cc2_support import (
    RESPONSE_TOPIC,
    FakePrinter,
    fake_printer,
    observer_of,
    target_of,
)

__all__ = ["fake_printer"]


@contextmanager
def dripping_camera(answer: bytes) -> Iterator[int]:
    """Sends its answer one byte at a time, each well within the time of a single read."""
    finished = threading.Event()

    with socket.create_server(("127.0.0.1", 0)) as listener:

        def serve() -> None:
            connection, _ = listener.accept()

            with connection:
                for byte in answer:
                    if finished.wait(0.05):
                        return

                    try:
                        connection.sendall(bytes([byte]))
                    except OSError:
                        # The app hung up, as it should.
                        return

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()

        try:
            yield listener.getsockname()[1]
        finally:
            finished.set()
            thread.join(timeout=5)


HEADERS = b"HTTP/1.1 200 OK\r\nContent-Type: multipart/x-mixed-replace; boundary=frame\r\n"


@pytest.mark.parametrize("answer", [b"HTTP/1.1 200 OK\r\nX: " + b"a" * 100, HEADERS + b"\r\n" * 20])
def test_a_camera_that_drips_its_headers_is_cut_off_in_time(answer: bytes) -> None:
    with dripping_camera(answer) as port:
        started = time.monotonic()

        with pytest.raises(httpx.TimeoutException):
            fetch_picture(target_of(9, camera_port=port), 10_000)

        # The whole picture may take one second here.
        assert time.monotonic() - started < 2


@pytest.mark.parametrize("quality_of_service", [1, 2])
def test_a_message_that_wants_a_receipt_ends_the_connection(
    fake_printer: FakePrinter, quality_of_service: int
) -> None:
    observer = observer_of(fake_printer)
    observer.observe()
    fake_printer.wait_until_quiet()

    topic = RESPONSE_TOPIC.encode()
    message = len(topic).to_bytes(2) + topic + b"\x00\x01" + b"{}"
    fake_printer.send_packet(3, message, flags=quality_of_service << 1)

    with pytest.raises(LinkError):
        observer.observe()
