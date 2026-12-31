"""No printer can keep the worker busy or fill its memory with one answer (I17, review C5)."""

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import httpx
import pytest

from filamentry.printer import bounded_http
from filamentry.printer.config import PrinterSettings
from filamentry.printer.contracts import ProviderDataError
from filamentry.printer.replay import ReplayBasic, _client

TIMEOUT_S = 0.6


@contextmanager
def _printer(answer: Callable[[BaseHTTPRequestHandler, Event], None]) -> Iterator[str]:
    """A misbehaving printer on this machine. The event tells it that the test is over."""
    finished = Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            # The app hangs up, as it should.
            with suppress(OSError):
                answer(self, finished)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    Thread(target=server.serve_forever, daemon=True).start()

    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        finished.set()
        server.shutdown()
        server.server_close()


def _drip(request: BaseHTTPRequestHandler, finished: Event, data: bytes) -> None:
    """One byte at a time, each well within the time a single read may take."""
    for byte in data:
        if finished.wait(0.05):
            return

        request.wfile.write(bytes([byte]))
        request.wfile.flush()


def _slow_body(request: BaseHTTPRequestHandler, finished: Event) -> None:
    request.send_response(200)
    request.end_headers()
    _drip(request, finished, b" " * 200)


def _slow_headers(request: BaseHTTPRequestHandler, finished: Event) -> None:
    _drip(request, finished, b"HTTP/1.1 200 OK\r\nX-Padding: " + b"a" * 200)


def _endless_body(request: BaseHTTPRequestHandler, finished: Event) -> None:
    request.send_response(200)
    request.end_headers()

    while not finished.is_set():
        request.wfile.write(b" " * 65536)


@pytest.mark.parametrize("answer", [_slow_body, _slow_headers])
def test_an_answer_in_small_pieces_is_cut_off_in_time(
    answer: Callable[[BaseHTTPRequestHandler, Event], None],
) -> None:
    with _printer(answer) as address:
        client = _client(address, PrinterSettings(http_timeout_s=TIMEOUT_S))
        started = time.monotonic()

        with pytest.raises(httpx.TimeoutException):
            ReplayBasic(client).observe()

        assert time.monotonic() - started < 3 * TIMEOUT_S


def test_an_answer_without_an_end_is_not_read_into_memory() -> None:
    with (
        _printer(_endless_body) as address,
        bounded_http.open_client(address, timeout_s=5) as client,
        pytest.raises(bounded_http.AnswerTooLarge) as refused,
    ):
        bounded_http.get(client, "/", max_bytes=100_000)

    # The observer then says that the printer answered, but not in a usable way.
    assert isinstance(refused.value, ProviderDataError)


def test_a_compressed_answer_is_refused_before_it_can_grow() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.headers["accept-encoding"] == "identity"

        return httpx.Response(200, headers={"content-encoding": "gzip"}, stream=_Unread())

    client = httpx.Client(base_url="http://printer.test", transport=httpx.MockTransport(answer))

    with pytest.raises(ProviderDataError):
        bounded_http.get(client, "/")


class _Unread(httpx.SyncByteStream):
    def __iter__(self) -> Iterator[bytes]:
        raise AssertionError("The body was read.")


def test_every_request_gets_its_own_time() -> None:
    def quick(request: BaseHTTPRequestHandler, finished: Event) -> None:
        finished.wait(TIMEOUT_S * 0.6)
        request.send_response(200)
        request.send_header("Content-Type", "application/json; charset=utf-8")
        request.end_headers()
        request.wfile.write(b"{}")

    with (
        _printer(quick) as address,
        bounded_http.open_client(address, timeout_s=TIMEOUT_S) as client,
    ):
        answers = [bounded_http.get(client, "/") for _ in range(3)]

    assert [(item.media_type, item.json()) for item in answers] == [("application/json", {})] * 3
