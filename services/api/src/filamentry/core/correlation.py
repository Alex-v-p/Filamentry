"""One correlation ID groups everything that belongs to one logical task."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from filamentry.core.ids import new_id

HEADER = "x-correlation-id"
SCOPE_KEY = "filamentry.correlation_id"

_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)


def current_correlation_id() -> str | None:
    return _correlation_id.get()


@contextmanager
def correlation(value: str | None = None) -> Iterator[str]:
    """Runs a block under ``value``, or under a new ID when there is none."""
    chosen = value or str(new_id())
    token = _correlation_id.set(chosen)

    try:
        yield chosen
    finally:
        _correlation_id.reset(token)


def _parse(value: bytes | None) -> str | None:
    """Accepts only a UUID, so a client cannot write arbitrary text into logs and history."""
    if value is None:
        return None

    try:
        return str(UUID(value.decode("ascii")))
    except ValueError:
        return None


class CorrelationMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        with correlation(_parse(dict(scope["headers"]).get(HEADER.encode()))) as value:
            # The handler for unexpected errors runs outside this block and reads it from here.
            scope[SCOPE_KEY] = value

            async def send_with_header(message: Message) -> None:
                if message["type"] == "http.response.start":
                    message["headers"] = [
                        *message.get("headers", []),
                        (HEADER.encode(), value.encode()),
                    ]
                await send(message)

            await self.app(scope, receive, send_with_header)
