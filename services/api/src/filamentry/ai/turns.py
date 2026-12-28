"""One model call at a time, for the API and the worker together (D8, "Three queues").

Questions go first, then camera checks, then background work. A job over several models or pictures
takes a turn for each one, so a question waits for one call at most. The connection test and the
check every minute take no turn.

The turn itself is an advisory lock of PostgreSQL: it is free again the moment its holder is gone,
however that ended. Who waits stands in ``ai_waiting_turns``. A waiter renews its row, so one that
died counts for a few seconds and then blocks nobody.
"""

import hashlib
import logging
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from sqlalchemy import Connection, case, delete, func, or_, select, update

from filamentry.ai.models import WaitingTurn
from filamentry.core.clock import utc_now
from filamentry.core.database import get_engine
from filamentry.core.ids import new_id

logger = logging.getLogger(__name__)

POLL_INTERVAL_S = 0.2
# A waiter that didn't renew its row for this long is gone.
WAITER_LIFE = timedelta(seconds=10)
_LOCK_ID = int.from_bytes(hashlib.sha256(b"ai:one-model-call").digest()[:8], signed=True)


class Queue(StrEnum):
    """In the order in which they get their turn."""

    QUESTIONS = "questions"  # also search by meaning and "Suggest one"
    CAMERA = "camera"
    EDIT_COMPARISON = "edit_comparison"
    BACKGROUND = "background"
    COMPARISON = "comparison"


class NoTurnError(Exception):
    """``until`` passed before it was this caller's turn. Nothing was asked."""


_RANK = case({str(queue): rank for rank, queue in enumerate(Queue)}, value=WaitingTurn.queue)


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
    while waiting and may raise, for example when the run was cancelled. Never take a turn inside
    another one: the second would wait for the first.
    """
    connection = _wait_for_turn(queue, until, run_id, checkpoint)

    try:
        yield
    finally:
        _give_back(connection)


def _wait_for_turn(
    queue: Queue, until: datetime, run_id: UUID | None, checkpoint: Callable[[], None]
) -> Connection:
    waiter_id = new_id()
    joined_at = utc_now()
    _join(waiter_id, queue, until, run_id, joined_at)

    try:
        while True:
            checkpoint()

            if utc_now() >= until:
                raise NoTurnError

            connection = _try_to_take(waiter_id, queue, until, run_id, joined_at)

            if connection is not None:
                return connection

            time.sleep(POLL_INTERVAL_S)
    finally:
        _leave(waiter_id)


def _connect() -> Connection:
    """Outside a transaction, so that nothing stays open during a model call."""
    return get_engine().connect().execution_options(isolation_level="AUTOCOMMIT")


def _join(
    waiter_id: UUID, queue: Queue, until: datetime, run_id: UUID | None, joined_at: datetime
) -> None:
    with _connect() as connection:
        connection.execute(
            WaitingTurn.__table__.insert().values(  # type: ignore[attr-defined]
                id=waiter_id,
                queue=str(queue),
                run_id=run_id,
                created_at=joined_at,
                ends_at=min(until, utc_now() + WAITER_LIFE),
            )
        )


def _try_to_take(
    waiter_id: UUID, queue: Queue, until: datetime, run_id: UUID | None, joined_at: datetime
) -> Connection | None:
    """The connection that holds the lock, or None when it is somebody else's turn."""
    now = utc_now()
    connection = _connect()

    try:
        connection.execute(delete(WaitingTurn).where(WaitingTurn.ends_at < now))
        renewed = connection.execute(
            update(WaitingTurn)
            .where(WaitingTurn.id == waiter_id)
            .values(ends_at=min(until, now + WAITER_LIFE))
        )

        # This process stood still for longer than a waiter lives, and another one tidied up.
        if renewed.rowcount == 0:
            _join(waiter_id, queue, until, run_id, joined_at)

        first = connection.scalar(
            select(WaitingTurn.id)
            .where(or_(WaitingTurn.id == waiter_id, WaitingTurn.ends_at >= now))
            .order_by(_RANK, WaitingTurn.created_at, WaitingTurn.id)
            .limit(1)
        )

        if first == waiter_id and connection.scalar(select(func.pg_try_advisory_lock(_LOCK_ID))):
            return connection
    except BaseException:
        connection.invalidate()
        connection.close()
        raise

    connection.close()

    return None


def _leave(waiter_id: UUID) -> None:
    try:
        with _connect() as connection:
            connection.execute(delete(WaitingTurn).where(WaitingTurn.id == waiter_id))
    except Exception as error:
        # The row ends by itself in a few seconds.
        logger.warning("A place in the AI queue was not given back (%s)", type(error).__name__)


def _give_back(connection: Connection) -> None:
    try:
        connection.execute(select(func.pg_advisory_unlock(_LOCK_ID)))
    except Exception as error:
        # Closing the connection for real gives the lock back as well.
        logger.warning("The AI turn ended with its connection (%s)", type(error).__name__)
        connection.invalidate()
    finally:
        connection.close()
