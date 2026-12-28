"""One model call at a time, questions first, and nobody blocked by somebody who is gone."""

import threading
import time
from collections.abc import Callable
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import turns
from filamentry.ai.models import WaitingTurn
from filamentry.ai.turns import NoTurnError, Queue
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work

pytestmark = pytest.mark.postgres

LONG_S = 20


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(turns, "POLL_INTERVAL_S", 0.02)


class _Callers:
    """Each caller is a thread that notes when its call begins and ends."""

    def __init__(self) -> None:
        self.log: list[str] = []
        self.threads: list[threading.Thread] = []

    def start(self, name: str, queue: Queue, work: Callable[[], None] = lambda: None) -> None:
        def call() -> None:
            with turns.turn(queue, until=utc_now() + timedelta(seconds=LONG_S)):
                self.log.append(f"{name} begins")
                work()
                self.log.append(f"{name} ends")

        thread = threading.Thread(target=call, daemon=True)
        thread.start()
        self.threads.append(thread)

    def finish(self) -> None:
        for thread in self.threads:
            thread.join(LONG_S)
            assert not thread.is_alive()


def _until(condition: Callable[[], bool]) -> None:
    ends_at = time.monotonic() + LONG_S

    while not condition():
        assert time.monotonic() < ends_at
        time.sleep(0.01)


def _waiting(factory: sessionmaker[Session]) -> list[str]:
    with unit_of_work(factory) as session:
        return list(session.scalars(select(WaitingTurn.queue)))


def test_a_question_waits_for_the_call_that_is_busy_and_then_goes_first(
    session_factory: sessionmaker[Session],
) -> None:
    callers = _Callers()
    node_answers = threading.Event()
    callers.start("model 1", Queue.BACKGROUND, lambda: _wait(node_answers))
    _until(lambda: callers.log == ["model 1 begins"])

    # In the order in which they would lose from each other.
    for count, (name, queue) in enumerate(
        [
            ("comparison", Queue.COMPARISON),
            ("model 2", Queue.BACKGROUND),
            ("edited model", Queue.EDIT_COMPARISON),
            ("picture", Queue.CAMERA),
            ("question 1", Queue.QUESTIONS),
            ("question 2", Queue.QUESTIONS),
        ],
        start=1,
    ):
        callers.start(name, queue)
        _until(lambda count=count: len(_waiting(session_factory)) == count)  # type: ignore[misc]

    assert callers.log == ["model 1 begins"]
    node_answers.set()
    callers.finish()

    expected = [
        "model 1",
        "question 1",
        "question 2",
        "picture",
        "edited model",
        "model 2",
        "comparison",
    ]
    assert callers.log == [f"{name} {part}" for name in expected for part in ("begins", "ends")]
    assert _waiting(session_factory) == []


def _wait(event: threading.Event) -> None:
    assert event.wait(LONG_S)


def test_a_holder_whose_connection_is_gone_gives_the_turn_away(
    session_factory: sessionmaker[Session],
) -> None:
    until = utc_now() + timedelta(seconds=LONG_S)
    # As a worker that is killed during a model call: nothing gives the turn back.
    connection = turns._wait_for_turn(Queue.BACKGROUND, until, None, lambda: None)

    with (
        pytest.raises(NoTurnError),
        turns.turn(Queue.QUESTIONS, until=utc_now() + timedelta(seconds=0.1)),
    ):
        pytest.fail("Two calls at a time")

    connection.invalidate()
    connection.close()

    with turns.turn(Queue.QUESTIONS, until=until):
        assert _waiting(session_factory) == []


def test_a_waiter_that_died_blocks_nobody(session_factory: sessionmaker[Session]) -> None:
    with unit_of_work(session_factory) as session:
        session.add(
            WaitingTurn(
                queue=Queue.QUESTIONS,
                run_id=uuid4(),
                created_at=utc_now() - timedelta(minutes=1),
                ends_at=utc_now() + timedelta(seconds=0.3),
            )
        )

    began_at = time.monotonic()

    with turns.turn(Queue.BACKGROUND, until=utc_now() + timedelta(seconds=LONG_S)):
        assert time.monotonic() - began_at >= 0.2

    assert _waiting(session_factory) == []


def test_a_waiter_that_is_cancelled_leaves_the_queue(
    session_factory: sessionmaker[Session],
) -> None:
    class Cancelled(Exception):
        pass

    looks = 0

    def checkpoint() -> None:
        nonlocal looks
        looks += 1

        if looks > 2:
            raise Cancelled

    until = utc_now() + timedelta(seconds=LONG_S)

    with (
        turns.turn(Queue.BACKGROUND, until=until),
        pytest.raises(Cancelled),
        turns.turn(Queue.QUESTIONS, until=until, checkpoint=checkpoint),
    ):
        pytest.fail("Two calls at a time")

    assert _waiting(session_factory) == []

    with turns.turn(Queue.BACKGROUND, until=until):
        pass


def test_a_call_that_fails_gives_its_turn_back(session_factory: sessionmaker[Session]) -> None:
    until = utc_now() + timedelta(seconds=LONG_S)

    with pytest.raises(ValueError, match="broken"), turns.turn(Queue.CAMERA, until=until):
        raise ValueError("broken")

    with turns.turn(Queue.BACKGROUND, until=until):
        pass
