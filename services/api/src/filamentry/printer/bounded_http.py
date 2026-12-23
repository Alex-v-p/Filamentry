"""HTTP to a printer with a limit on the whole answer. Every provider that uses HTTP goes here.

An ordinary HTTP timeout counts per read: a printer that sends one byte every few seconds would
keep the worker busy for ever. Here one deadline covers connecting, the headers and the body.
Only the lookup of a host name is outside it; printers are configured by address.
"""

import json
import logging
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpcore
import httpx

from filamentry.printer.contracts import ProviderDataError

# Far more than any status report. A picture has its own limit in the settings.
MAX_STATUS_BYTES = 1_000_000

# These log the address of each request; a printer address does not belong in a log.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)


class AnswerTooLarge(ProviderDataError):
    """The printer sent more than the app is willing to read."""


# --- One deadline per request ---------------------------------------------------------------------


class _Deadline(threading.local):
    """When the current request of this thread must be over."""

    ends_at = float("inf")

    def start(self, seconds: float) -> None:
        self.ends_at = time.monotonic() + seconds

    def cap(self, timeout: float | None, error: type[Exception]) -> float:
        """The time one step may take: its own timeout, or what is left of the whole."""
        left = self.ends_at - time.monotonic()

        if left <= 0:
            raise error("The printer took too long to answer.")

        return left if timeout is None else min(timeout, left)


class _TimedStream(httpcore.NetworkStream):
    def __init__(self, stream: httpcore.NetworkStream, deadline: _Deadline) -> None:
        self._stream = stream
        self._deadline = deadline

    def read(self, max_bytes: int, timeout: float | None = None) -> bytes:
        return self._stream.read(max_bytes, self._deadline.cap(timeout, httpcore.ReadTimeout))

    def write(self, buffer: bytes, timeout: float | None = None) -> None:
        self._stream.write(buffer, self._deadline.cap(timeout, httpcore.WriteTimeout))

    def close(self) -> None:
        self._stream.close()

    def start_tls(
        self, ssl_context: Any, server_hostname: str | None = None, timeout: float | None = None
    ) -> httpcore.NetworkStream:
        left = self._deadline.cap(timeout, httpcore.ConnectTimeout)

        return _TimedStream(
            self._stream.start_tls(ssl_context, server_hostname, left), self._deadline
        )

    def get_extra_info(self, info: str) -> Any:
        return self._stream.get_extra_info(info)


class _TimedBackend(httpcore.SyncBackend):
    def __init__(self, deadline: _Deadline) -> None:
        self._deadline = deadline

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.NetworkStream:
        left = self._deadline.cap(timeout, httpcore.ConnectTimeout)
        stream = super().connect_tcp(host, port, left, local_address, socket_options)

        return _TimedStream(stream, self._deadline)


class _TimedTransport(httpx.HTTPTransport):
    def __init__(self, timeout_s: float) -> None:
        super().__init__(trust_env=False)
        self._timeout_s = timeout_s
        self._deadline = _Deadline()

        # httpx has no public way to pass a network backend; httpcore, which it wraps, does.
        self._pool = httpcore.ConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            network_backend=_TimedBackend(self._deadline),
        )

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        self._deadline.start(self._timeout_s)

        return super().handle_request(request)


# --- Client and requests --------------------------------------------------------------------------


def open_client(base_url: str, *, timeout_s: float) -> httpx.Client:
    """``timeout_s`` is for a whole request, up to the last byte of its answer.

    No proxy from the environment and no redirects: the address is the configured one only.
    """
    return httpx.Client(
        base_url=base_url,
        timeout=timeout_s,
        transport=_TimedTransport(timeout_s),
        trust_env=False,
        follow_redirects=False,
    )


@dataclass(frozen=True)
class Answer:
    status_code: int
    media_type: str
    body: bytes

    def json(self) -> Any:
        """Raises ValueError when it is something else."""
        return json.loads(self.body)


@contextmanager
def stream(
    client: httpx.Client,
    path: str,
    *,
    params: dict[str, str] | None = None,
    expected_errors: tuple[int, ...] = (),
) -> Iterator[httpx.Response]:
    """An answer to read piece by piece, for one that has no end. The caller limits its size.

    Raises httpx.HTTPStatusError for an error status that is not in ``expected_errors``.
    """
    # A small compressed answer can unpack to gigabytes, so none is asked for or accepted.
    headers = {"Accept-Encoding": "identity"}

    with client.stream("GET", path, params=params, headers=headers) as response:
        if response.status_code not in expected_errors:
            response.raise_for_status()

        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise ProviderDataError("The printer sent a compressed answer.")

        yield response


def get(
    client: httpx.Client,
    path: str,
    *,
    params: dict[str, str] | None = None,
    max_bytes: int = MAX_STATUS_BYTES,
    expected_errors: tuple[int, ...] = (),
) -> Answer:
    """Reads one answer, up to ``max_bytes``.

    Raises httpx.HTTPStatusError for an error status that is not in ``expected_errors``, and
    AnswerTooLarge as soon as there is more than the limit.
    """
    body = bytearray()

    with stream(client, path, params=params, expected_errors=expected_errors) as response:
        for chunk in response.iter_bytes():
            body.extend(chunk)

            if len(body) > max_bytes:
                raise AnswerTooLarge("The printer sent too much.")

    return Answer(
        status_code=response.status_code,
        media_type=response.headers.get("content-type", "").partition(";")[0].strip(),
        body=bytes(body),
    )
