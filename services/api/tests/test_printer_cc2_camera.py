"""The CC2 camera: one bounded GET per picture, and the same picture for every viewer."""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from filamentry.printer.cc2 import Cc2Observer
from filamentry.printer.cc2_camera import fetch_picture
from filamentry.printer.cc2_protocol import ProviderDataError
from filamentry.printer.config import PrinterSettings
from tests.test_printer_cc2_support import ACCESS_CODE, target_of

PICTURE = b"\xff\xd8\xff\xe0" + b"synthetic picture" * 20 + b"\xff\xd9"
STREAM = "multipart/x-mixed-replace; boundary=--frame"
MAX_BYTES = 10_000

type Write = Callable[[bytes], object]


def part(data: bytes) -> bytes:
    return b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + data + b"\r\n"


@contextmanager
def camera(
    send: Callable[[Write], object], *, content_type: str = STREAM, status: int = 200
) -> Iterator[tuple[int, list[str]]]:
    """Serves one kind of answer and records what was asked, headers included."""
    requests: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            requests.append(f"{self.command} {self.path}\n{self.headers}")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Location", "/elsewhere")
            self.end_headers()

            try:
                send(self.wfile.write)
            except OSError:
                # The app hangs up as soon as it has a picture.
                self.close_connection = True

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
    thread.start()

    try:
        yield server.server_address[1], requests
    finally:
        server.shutdown()
        server.server_close()


def two_pictures(write: Write) -> None:
    write(part(PICTURE))
    write(part(b"\xff\xd8\xff second"))


def test_the_first_whole_picture_is_taken_without_the_access_code() -> None:
    with camera(two_pictures) as (port, requests):
        frame = fetch_picture(target_of(9, camera_port=port), MAX_BYTES)

    assert (frame.data, frame.media_type, frame.simulated) == (PICTURE, "image/jpeg", False)
    assert len(requests) == 1
    assert requests[0].startswith("GET /")
    assert ACCESS_CODE not in requests[0]


def test_a_picture_that_arrives_in_pieces_is_whole() -> None:
    def in_pieces(write: Write) -> None:
        data = part(PICTURE) + part(PICTURE)

        for start in range(0, len(data), 7):
            write(data[start : start + 7])

    with camera(in_pieces) as (port, _):
        assert fetch_picture(target_of(9, camera_port=port), MAX_BYTES).data == PICTURE


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (part(PICTURE) * 2, "text/html"),
        (part(PICTURE) * 2, "multipart/x-mixed-replace"),
        (part(b"<svg onload='x'/>") * 2, STREAM),
        (part(PICTURE[:-2]) * 2, STREAM),
        # Cut off: the stream ends inside the picture.
        (part(PICTURE)[:-10], STREAM),
        (b"--frame\r\n\r\n\xff\xd8\xff" + b"x" * 100_000, STREAM),
        (b"", STREAM),
    ],
)
def test_anything_but_a_bounded_whole_jpeg_is_refused(body: bytes, content_type: str) -> None:
    with (
        camera(lambda write: write(body), content_type=content_type) as (port, _),
        pytest.raises(ProviderDataError),
    ):
        fetch_picture(target_of(9, camera_port=port), MAX_BYTES)


@pytest.mark.parametrize("status", [302, 401, 503])
def test_an_error_or_redirect_is_not_followed(status: int) -> None:
    with camera(two_pictures, status=status) as (port, requests):
        with pytest.raises(httpx.HTTPStatusError):
            fetch_picture(target_of(9, camera_port=port), MAX_BYTES)

        assert len(requests) == 1


def test_a_slow_trickle_ends_in_a_timeout() -> None:
    def trickle(write: Write) -> None:
        for _ in range(100):
            write(b"x")
            time.sleep(0.05)

    with camera(trickle) as (port, _), pytest.raises(httpx.TimeoutException):
        fetch_picture(target_of(9, camera_port=port), MAX_BYTES)


def test_the_camera_is_asked_once_per_interval() -> None:
    with camera(two_pictures) as (port, requests):
        observer = Cc2Observer(target_of(9, camera_port=port), PrinterSettings())
        frames = [observer.fetch_frame() for _ in range(5)]
        observer._frame_due_at = 0
        later = observer.fetch_frame()

    assert len(requests) == 2
    assert len({frame.received_at for frame in frames if frame}) == 1
    assert later is not None and frames[0] is not None
    # A new look at the same picture: a frozen camera is recognised by its key.
    assert later.received_at > frames[0].received_at
    assert later.frame_key == frames[0].frame_key
