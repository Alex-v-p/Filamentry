"""A save that may have been stored is never treated as not saved (I356).

The failures happen in the real commit of a request, and the outcome is read from the database.
"""

from collections.abc import Callable
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import get_engine

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]
BreakOnce = Callable[[str, Callable[[Session], None]], None]

SPOOLS = "/api/v1/spools"


@pytest.fixture
def key() -> str:
    return str(uuid4())


@pytest.fixture
def break_once(session_factory: Factory) -> BreakOnce:
    """Lets one step of the next commit go wrong; later commits work again."""

    def install(moment: str, step: Callable[[Session], None]) -> None:
        waiting = [step]

        def run_step(session: Session) -> None:
            # The end of a savepoint is reported as a commit too.
            if waiting and not session.in_nested_transaction():
                waiting.pop()(session)

        event.listen(session_factory, moment, run_step)

    return install


def _lose_the_connection(session: Session) -> None:
    """The database ends this session after the insert, before the commit reaches it."""
    session.flush()
    process = session.scalar(select(func.pg_backend_pid()))

    with get_engine().connect() as other:
        other.execute(select(func.pg_terminate_backend(process, 5000)))


def _lose_the_confirmation(_: Session) -> None:
    """Stored, but the connection dropped before the database could say so."""
    lost = psycopg.OperationalError("server closed the connection unexpectedly")

    raise OperationalError("COMMIT", {}, lost, connection_invalidated=True)


def _crash(_: Session) -> None:
    raise RuntimeError("synthetic mistake after the commit")


def _add_spool(client: TestClient, key: str) -> Any:
    spool = {"label": "Black E", "material": "PLA"}

    return client.post(SPOOLS, json=spool, headers={"Idempotency-Key": key})


def _outcome(client: TestClient, key: str) -> Any:
    return client.post(f"/api/v1/system/saves/{key}/outcome").json()


def _spool_count(client: TestClient) -> int:
    return int(client.get(SPOOLS).json()["total"])


def _assert_uncertain(answer: Any) -> None:
    """The page may conclude nothing from this answer, so it looks the key up."""
    assert (answer.status_code, answer.json()["code"]) == (500, "internal_error")
    assert answer.json()["about_key"] is False
    assert "nothing was" not in answer.json()["detail"].lower()


def test_a_commit_that_fails_leaves_one_spool_after_the_next_try(
    client: TestClient, break_once: BreakOnce, key: str
) -> None:
    break_once("before_commit", _lose_the_connection)

    _assert_uncertain(_add_spool(client, key))
    assert _spool_count(client) == 0

    assert _add_spool(client, key).status_code == 201
    assert _add_spool(client, key).status_code == 201
    assert _spool_count(client) == 1


@pytest.mark.parametrize("fail", [_lose_the_confirmation, _crash])
def test_a_stored_spool_whose_answer_became_a_500_is_not_added_again(
    client: TestClient,
    break_once: BreakOnce,
    key: str,
    fail: Callable[[Session], None],
) -> None:
    break_once("after_commit", fail)

    _assert_uncertain(_add_spool(client, key))

    outcome = _outcome(client, key)
    repeated = _add_spool(client, key)

    assert outcome["state"] == "done"
    assert (repeated.status_code, repeated.json()) == (201, outcome["result"])
    assert _spool_count(client) == 1


def test_a_repeat_after_a_lost_answer_returns_the_first_result(
    client: TestClient, key: str
) -> None:
    lost = _add_spool(client, key)

    assert _add_spool(client, key).json() == lost.json()
    assert _spool_count(client) == 1


def test_a_look_up_after_a_failed_commit_closes_the_key(
    client: TestClient, break_once: BreakOnce, key: str
) -> None:
    break_once("before_commit", _lose_the_connection)
    _add_spool(client, key)

    assert _outcome(client, key)["state"] == "closed"
    assert _add_spool(client, key).json()["code"] == "request_closed"
    assert _spool_count(client) == 0
