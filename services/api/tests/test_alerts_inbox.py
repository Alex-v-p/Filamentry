"""The inbox over HTTP: listing, the bell, owner actions and muting (I138)."""

from datetime import timedelta
from threading import Thread
from typing import Any
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, ActivityFilter
from filamentry.alerts import service as alerts
from filamentry.alerts.contracts import AlertCategory, AlertSignal
from filamentry.core.clock import utc_now
from tests.test_alerts_support import close_by_owner, running_print, signal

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


def _mark(client: TestClient, alert_id: str, *, seen: bool) -> dict[str, Any]:
    """Like the page does: with the ``new_since`` it shows."""
    url = f"/api/v1/alerts/{alert_id}"
    body = {"seen": seen, "new_since": client.get(url).json()["new_since"]}
    detail: dict[str, Any] = client.put(f"{url}/seen", json=body).json()

    return detail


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


def test_an_old_problem_that_is_still_going_on_stays_on_today_and_since(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    (alert_id,) = _report(session_factory, signal(AlertCategory.CAMERA_INTERRUPTED, 0))
    _mark(client, alert_id, seen=True)

    assert _list(client, today=True)["total"] == 1
    assert _list(client, since=utc_now().isoformat())["total"] == 1

    with session_factory.begin() as session:
        close_by_owner(session, UUID(alert_id))

    assert _list(client, today=True)["total"] == 0


def test_an_answered_problem_or_a_noted_failure_marked_as_new_is_not_to_look_at(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    attempt_id = uuid4()
    problem, failure = _report(
        session_factory,
        signal(AlertCategory.VISUAL_FAILURE, 0, attempt_id=attempt_id),
        signal(AlertCategory.PRINTER_FAILURE, 0, attempt_id=attempt_id),
    )
    client.post(f"/api/v1/alerts/{problem}/answer", json={"answer": "confirmed"}, headers=_key())

    with session_factory.begin() as session:
        alerts.handle_print_result(session, OWNER, attempt_id)

    for alert_id in (problem, failure):
        _mark(client, alert_id, seen=False)

    assert _bell(client) == (2, 0)
    assert _list(client, to_look_at=True)["total"] == 0


def test_a_page_read_waits_for_an_alert_that_is_being_reported(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    pages: list[dict[str, Any]] = []
    reader = Thread(target=lambda: pages.append(_list(client)))

    with session_factory.begin() as session:
        alerts.report(session, signal(AlertCategory.CAMERA_INTERRUPTED, 0))
        reader.start()
        reader.join(timeout=0.5)
        assert reader.is_alive()

    reader.join(timeout=10)

    assert pages[0]["total"] == 1


def test_mark_all_seen_cannot_reach_past_now(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    later = utc_now() + timedelta(days=1)

    with patch("filamentry.alerts.grouping.utc_now", return_value=later):
        _report(session_factory, signal(AlertCategory.CAMERA_INTERRUPTED, 0))

    body = {"as_of": "2100-01-01T00:00:00Z"}
    answer = client.post("/api/v1/alerts/seen", json=body, headers=_key())

    assert answer.json() == {"changed": 0}


def test_opening_changes_nothing_and_marking_seen_is_repeat_safe(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    (alert_id,) = _report(session_factory, signal(AlertCategory.CAMERA_INTERRUPTED, 0))

    detail = client.get(f"/api/v1/alerts/{alert_id}").json()
    assert detail["is_new"] and detail["finding_count"] == 1 and _bell(client) == (1, 0)

    for _ in range(2):
        seen = _mark(client, alert_id, seen=True)

    assert not seen["is_new"] and seen["state"] == "open" and _bell(client) == (0, 0)
    assert _actions(session_factory).count("alert.seen") == 1


def test_mark_all_seen_leaves_what_arrived_after_the_page_was_read(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    _report(session_factory, signal(AlertCategory.CAMERA_INTERRUPTED, 0))
    as_of = _list(client)["as_of"]
    _report(session_factory, signal(AlertCategory.TEMPERATURE, 1))
    headers = _key()

    answer = client.post("/api/v1/alerts/seen", json={"as_of": as_of}, headers=headers)
    saved = answer.json()
    assert answer.status_code == 200
    assert saved == {"changed": 1, "event_id": str(UUID(saved["event_id"]))}
    assert _actions(session_factory).count("alerts.all_seen") == 1

    replay = client.post("/api/v1/alerts/seen", json={"as_of": as_of}, headers=headers)
    assert replay.status_code == 200
    assert replay.json() == saved
    assert _actions(session_factory).count("alerts.all_seen") == 1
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


def test_only_a_possible_problem_takes_an_answer(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    (alert_id,) = _report(session_factory, signal(AlertCategory.CAMERA_INTERRUPTED, 0))
    refused = client.post(
        f"/api/v1/alerts/{alert_id}/answer", json={"answer": "dismissed"}, headers=_key()
    )

    assert (refused.status_code, refused.json()["code"]) == (409, "not_answerable")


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
    with session_factory.begin() as session:
        attempt_id = running_print(session)

    muted = _mute(client, "printer_failure", muted=True, version=0, attempt_id=str(attempt_id))
    assert muted == 200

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


def test_muting_twice_with_one_key_is_one_change_that_can_be_looked_up(
    client: TestClient,
) -> None:
    url = "/api/v1/alerts/kinds/printer_failure"
    key = {"Idempotency-Key": "mute-failures-1"}
    body = {"muted": True, "version": 0}

    first = client.put(url, json=body, headers=key)
    second = client.put(url, json=body, headers=key)
    assert (first.status_code, second.status_code) == (200, 200), second.text
    assert first.json() == second.json()

    # A late repeat gives no second change, also after the owner turned the kind on again.
    assert client.put(url, json={"muted": False, "version": 1}).status_code == 200
    late = client.put(url, json=body, headers=key).json()["items"]
    assert not next(one for one in late if one["kind"] == "printer_failure")["muted"]

    outcome = client.post("/api/v1/system/saves/mute-failures-1/outcome").json()
    assert outcome["state"] == "done"
