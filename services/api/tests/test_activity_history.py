"""Reading the history: filters, order, related events and that nothing can change it."""

from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import routes, service
from filamentry.activity.contracts import APP, OWNER, ActivityEvent, ActivityOutcome
from filamentry.core.clock import utc_now
from filamentry.core.correlation import correlation
from filamentry.core.database import unit_of_work
from filamentry.core.ids import new_id

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]

SPOOL = new_id()


def _record(factory: Factory, event: ActivityEvent, task: str | None = None) -> UUID:
    with correlation(task), unit_of_work(factory) as session:
        return service.record(session, event)


@pytest.fixture
def history(session_factory: Factory) -> dict[str, Any]:
    task = str(new_id())
    weighed = _record(
        session_factory,
        ActivityEvent(OWNER, "spool.weighed", "spool", SPOOL, "Weighed B-07: 100% sure."),
        task,
    )
    warned = _record(
        session_factory,
        ActivityEvent(APP, "alert.raised", "alert", new_id(), "Spool is running low."),
        task,
    )
    failed = _record(
        session_factory,
        ActivityEvent(
            APP,
            "import.failed",
            "model",
            None,
            "Import failed.",
            outcome=ActivityOutcome.FAILED,
            target_label="NAS drive rail",
        ),
    )

    return {"task": task, "weighed": weighed, "warned": warned, "failed": failed}


def _ids(client: TestClient, **filters: str) -> list[str]:
    return [item["id"] for item in client.get("/api/v1/activity", params=filters).json()["items"]]


def test_newest_comes_first_in_pages(client: TestClient, history: dict[str, Any]) -> None:
    page = client.get("/api/v1/activity", params={"limit": 2}).json()

    assert page["total"] == 3
    assert [item["id"] for item in page["items"]] == [
        str(history["failed"]),
        str(history["warned"]),
    ]
    assert _ids(client, limit="2", offset="2") == [str(history["weighed"])]


@pytest.mark.parametrize(
    ("filters", "expected"),
    [
        ({"actor_type": "owner"}, ["weighed"]),
        ({"action": "alert.raised"}, ["warned"]),
        ({"target_type": "spool", "target_id": str(SPOOL)}, ["weighed"]),
        ({"outcome": "failed"}, ["failed"]),
        ({"q": "drive RAIL"}, ["failed"]),
        ({"q": "running"}, ["warned"]),
        # A typed % is a character, not a wildcard.
        ({"q": "100%"}, ["weighed"]),
        ({"q": "%"}, ["weighed"]),
    ],
)
def test_filters(
    client: TestClient,
    history: dict[str, Any],
    filters: dict[str, str],
    expected: list[str],
) -> None:
    assert _ids(client, **filters) == [str(history[name]) for name in expected]


def test_time_and_task_filters(client: TestClient, history: dict[str, Any]) -> None:
    later = (utc_now() + timedelta(minutes=1)).isoformat()

    assert _ids(client, since=later) == []
    assert len(_ids(client, until=later)) == 3
    assert len(_ids(client, correlation_id=history["task"])) == 2
    assert client.get("/api/v1/activity?since=2026-01-01T10:00:00").status_code == 422


def test_one_event_comes_with_its_task(client: TestClient, history: dict[str, Any]) -> None:
    detail = client.get(f"/api/v1/activity/{history['warned']}").json()

    assert detail["event"]["id"] == str(history["warned"])
    assert [item["id"] for item in detail["related"]] == [str(history["weighed"])]
    assert client.get(f"/api/v1/activity/{new_id()}").status_code == 404


def test_a_cut_off_task_says_how_much_there_is(
    client: TestClient, history: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes, "RELATED_LIMIT", 0)

    detail = client.get(f"/api/v1/activity/{history['warned']}").json()

    assert detail["related"] == []
    assert detail["related_total"] == 1


@pytest.mark.parametrize(
    "filters",
    [
        {"q": "a\x00b"},
        {"action": "a\x00b"},
        {"target_type": "x" * 101},
        {"since": "0001-01-01T00:00:00+14:00"},
        {"until": "9999-12-31T23:59:59-14:00"},
        {"offset": str(2**63)},
    ],
)
def test_impossible_filter_values_are_refused(client: TestClient, filters: dict[str, str]) -> None:
    assert client.get("/api/v1/activity", params=filters).status_code == 422


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_history_cannot_be_changed(
    client: TestClient, history: dict[str, Any], method: str
) -> None:
    answer = client.request(method, f"/api/v1/activity/{history['weighed']}")

    assert answer.status_code == 405
    assert len(_ids(client)) == 3
