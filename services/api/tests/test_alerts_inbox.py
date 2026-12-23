"""The inbox over HTTP: listing, the bell, owner actions and muting (I138)."""

from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import ActivityFilter
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal
from filamentry.core.clock import utc_now
from tests.test_alerts_support import signal

pytestmark = pytest.mark.postgres


def _report(factory: sessionmaker[Session], *signals: AlertSignal) -> list[str]:
    with factory.begin() as session:
        return [str(alerts.report(session, item).incident_id) for item in signals]


def _key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


def _list(client: TestClient, **params: Any) -> dict[str, Any]:
    page: dict[str, Any] = client.get("/api/v1/alerts", params=params).json()

    return page


def _bell(client: TestClient) -> tuple[int, int]:
    summary = client.get("/api/v1/alerts/summary").json()

    return summary["new_count"], summary["failures_while_muted"]


def _mute(client: TestClient, kind: str, *, muted: bool, version: int, **extra: Any) -> int:
    body = {"muted": muted, "version": version, **extra}
    return int(client.put(f"/api/v1/alerts/kinds/{kind}", json=body).status_code)


def _actions(factory: sessionmaker[Session]) -> list[str]:
    with factory() as session:
        entries, _ = activity.list_events(session, ActivityFilter(), limit=100, offset=0)

        return [entry.action for entry in entries]


def test_the_list_filters_pages_and_counts_per_kind(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    _report(
        session_factory,
        signal(AlertCategory.CAMERA_INTERRUPTED, 0),
        signal(AlertCategory.VISUAL_FAILURE, 1, title="Loose strands"),
        signal(AlertCategory.PRINT_FINISHED, 2, attempt_id=uuid4()),
    )

    page = _list(client, limit=1, offset=1)
    filtered = _list(client, kind=["possible_problem", "camera"])
    found = _list(client, q="STRANDS loose")
    counts = {item["kind"]: item["count"] for item in filtered["kind_counts"]}

    assert (page["total"], page["items"][0]["category"]) == (3, "visual_failure")
    assert [item["kind"] for item in filtered["items"]] == ["possible_problem", "camera"]
    assert (counts["ended"], counts["status"]) == (1, 0)
    assert found["total"] == 1
    assert _list(client, to_look_at=True)["total"] == 1
    assert _list(client, q="100%")["total"] == 0


def test_opening_changes_nothing_and_marking_seen_is_repeat_safe(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    (alert_id,) = _report(session_factory, signal(AlertCategory.CAMERA_INTERRUPTED, 0))

    detail = client.get(f"/api/v1/alerts/{alert_id}").json()
    assert detail["is_new"] and detail["finding_count"] == 1 and _bell(client) == (1, 0)

    for _ in range(2):
        seen = client.put(f"/api/v1/alerts/{alert_id}/seen", json={"seen": True}).json()

    assert not seen["is_new"] and seen["state"] == "open" and _bell(client) == (0, 0)
    assert _actions(session_factory).count("alert.seen") == 1


def test_mark_all_seen_leaves_what_arrived_after_the_page_was_read(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    _report(session_factory, signal(AlertCategory.CAMERA_INTERRUPTED, 0))
    as_of = _list(client)["as_of"]
    _report(session_factory, signal(AlertCategory.TEMPERATURE, 1))
    headers = _key()

    for _ in range(2):
        answer = client.post("/api/v1/alerts/seen", json={"as_of": as_of}, headers=headers)
        assert answer.json() == {"changed": 1}

    assert _bell(client) == (1, 0)


def test_an_answer_can_be_given_changed_and_taken_back(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    (alert_id,) = _report(
        session_factory, signal(AlertCategory.VISUAL_FAILURE, 0, attempt_id=uuid4())
    )
    url = f"/api/v1/alerts/{alert_id}/answer"

    dismissed = client.post(url, json={"answer": "dismissed"}, headers=_key()).json()
    confirmed = client.post(url, json={"answer": "confirmed"}, headers=_key()).json()
    undone = client.post(url, json={"answer": None}, headers=_key()).json()

    assert (dismissed["state"], dismissed["closed_by"], dismissed["is_new"]) == (
        "closed",
        "owner",
        False,
    )
    assert (confirmed["state"], confirmed["answer"]) == ("open", "confirmed")
    assert (undone["answer"], undone["is_new"]) == (None, True)


def test_only_a_possible_problem_takes_an_answer_and_any_alert_can_be_closed(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    (alert_id,) = _report(session_factory, signal(AlertCategory.CAMERA_INTERRUPTED, 0))
    refused = client.post(
        f"/api/v1/alerts/{alert_id}/answer", json={"answer": "dismissed"}, headers=_key()
    )
    headers = _key()

    for _ in range(2):
        closed = client.post(f"/api/v1/alerts/{alert_id}/resolve", headers=headers).json()

    assert (refused.status_code, refused.json()["code"]) == (409, "not_answerable")
    assert (closed["state"], closed["closed_by"]) == ("closed", "owner")
    # Nobody saw the problem end.
    assert closed["periods"][0]["ended_at"] is None
    assert _actions(session_factory).count("alert.resolved") == 1


def test_a_failure_while_muted_comes_back_when_muting_ends(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    assert _mute(client, "printer_failure", muted=True, version=0) == 200
    assert _mute(client, "camera", muted=True, version=0) == 200
    _report(
        session_factory,
        signal(AlertCategory.PRINTER_FAILURE, 0, attempt_id=uuid4()),
        signal(AlertCategory.CAMERA_INTERRUPTED, 0),
    )

    assert _bell(client) == (0, 1)
    assert _list(client)["total"] == 0
    assert _list(client, kind="camera")["items"][0]["is_muted"]

    assert _mute(client, "printer_failure", muted=False, version=1) == 200
    assert _mute(client, "camera", muted=False, version=1) == 200

    # Only the failure is still new; what else was recorded while muted counts as seen.
    assert _bell(client) == (1, 0)
    assert _list(client)["total"] == 2


def test_muting_until_a_print_ends_shows_that_failure(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    attempt_id = uuid4()
    _mute(client, "printer_failure", muted=True, version=0, attempt_id=str(attempt_id))

    _report(session_factory, signal(AlertCategory.PRINTER_FAILURE, 0, attempt_id=attempt_id))

    assert _bell(client) == (1, 0)


def test_a_muting_in_the_past_or_on_an_old_version_is_refused(client: TestClient) -> None:
    past = (utc_now() - timedelta(minutes=1)).isoformat()
    ahead = (utc_now() + timedelta(hours=1)).isoformat()

    assert _mute(client, "camera", muted=True, version=0, until=past) == 422
    assert _mute(client, "camera", muted=True, version=0) == 200
    # The same request again changes nothing; a different one needs the current version.
    assert _mute(client, "camera", muted=True, version=0) == 200
    assert _mute(client, "camera", muted=True, version=0, until=ahead) == 409
