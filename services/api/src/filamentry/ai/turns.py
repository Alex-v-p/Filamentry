"""One model call at a time, for the API and the worker together (D8, "Three queues").

Questions go first, then camera checks, then background work. A job over several models or pictures
takes a turn for each one, so a question waits for one call at most. The connection test and the
check every minute take no turn.

For now everything is let through at once: nobody waits, and ``ai_waiting_turns`` stays empty.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from enum import StrEnum
from uuid import UUID


class Queue(StrEnum):
    """In the order in which they get their turn."""

    QUESTIONS = "questions"  # also search by meaning and "Suggest one"
    CAMERA = "camera"
    BACKGROUND = "background"


class NoTurnError(Exception):
    """``until`` passed before it was this caller's turn. Nothing was asked."""


@contextmanager
def turn(
    queue: Queue,
    *,
    until: datetime,
    run_id: UUID | None = None,
    checkpoint: Callable[[], None] = lambda: None,
) -> Iterator[None]:
    """Holds the turn for the ``with`` block: one model call, without an open transaction.

    ``until`` is on the real clock; after it ``NoTurnError`` is raised. ``checkpoint`` is called
    while waiting and may raise, for example when the run was cancelled.
    """
    yield
