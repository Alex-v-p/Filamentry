"""Days away and days at home at other times: they save by themselves."""

from datetime import date
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from filamentry.planner import preferences
from tests.test_planner_settings_support import (
    DATES,
    away,
    days_ahead,
    history,
    line,
    save,
    undo,
)

pytestmark = pytest.mark.postgres


def _add(client: TestClient, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post(DATES, json=body)
    assert response.status_code == 201, response.text

    added: dict[str, Any] = response.json()

    return added


def _listed(client: TestClient) -> list[dict[str, Any]]:
    listed: list[dict[str, Any]] = client.get(DATES).json()["items"]

    return listed


def test_dates_are_listed_by_start_and_a_repeat_adds_none(client: TestClient) -> None:
    later = away(10, 11)
    key = {"Idempotency-Key": str(uuid4())}
    client.post(DATES, json=later, headers=key)
    client.post(DATES, json=later, headers=key)
    sooner = _add(client, away(1, 2))

    listed = _listed(client)

    assert [one["first_day"] for one in listed] == [sooner["first_day"], later["first_day"]]
    assert [entry["action"] for entry in history(client)] == ["dates.added", "dates.added"]


@pytest.mark.parametrize(
    ("body", "code"),
    [
        (away(-1, 2), "date_in_past"),
        (away(5, 4), "last_day_before_first"),
        (away(5, 5, from_time="09:00", until_time="09:00"), "ends_before_start"),
        (away(360, 400), "date_too_far"),
        (away(2, 3, kind="home", until_time="23:30"), "asleep_at_end"),
        (away(2, 3, kind="home", until_time="09:00"), "same_start_and_end"),
    ],
)
def test_dates_that_do_not_work_are_refused(
    client: TestClient, body: dict[str, Any], code: str
) -> None:
    response = client.post(DATES, json=body)

    assert (response.status_code, response.json()["code"]) == (422, code)
    assert _listed(client) == []


def test_two_sets_of_dates_never_share_a_day(client: TestClient) -> None:
    _add(client, away(3, 5))

    response = client.post(DATES, json=away(5, 6))

    assert response.json()["code"] == "dates_overlap"
    assert response.json()["context"]["last_day"] == days_ahead(5)


def test_sleep_hours_cannot_move_over_days_at_home(client: TestClient) -> None:
    _add(client, away(3, 4, kind="home", from_time="08:00", until_time="22:00"))

    response = save(client, sleep_hours=line("21:00", "05:00"))

    assert response.json()["code"] == "sleep_over_dates"


def test_a_change_sends_the_version_it_read(client: TestClient) -> None:
    added = _add(client, away(3, 4))
    address = f"{DATES}/{added['id']}"
    first = client.put(address, json={**away(3, 6), "version": added["version"]})
    stale = client.put(address, json={**away(3, 7), "version": added["version"]})

    assert first.json()["last_day"] == days_ahead(6)
    assert (stale.status_code, stale.json()["code"]) == (409, "changed_elsewhere")


def test_removed_dates_come_back_with_undo_and_leave_with_put_back(client: TestClient) -> None:
    added = _add(client, away(3, 4))
    removed = client.delete(f"{DATES}/{added['id']}").json()
    assert _listed(client) == []

    undone = undo(client, removed["event_id"])
    assert [one["id"] for one in _listed(client)] == [added["id"]]

    undo(client, undone["event_id"])
    assert _listed(client) == []


def test_adding_cannot_be_undone_after_the_dates_changed(client: TestClient) -> None:
    added = _add(client, away(3, 4))
    client.put(f"{DATES}/{added['id']}", json={**away(3, 5), "version": added["version"]})

    response = client.post(f"/api/v1/planner/undo/{added['event_id']}")

    assert response.json()["code"] == "cannot_be_undone"
    assert len(_listed(client)) == 1


def test_dates_that_have_started_keep_their_start(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    added = _add(client, away(1, 5))
    address = f"{DATES}/{added['id']}"
    # Three days later.
    later = date.fromisoformat(days_ahead(3))
    monkeypatch.setattr(preferences, "today", lambda _: later)
    sent = {**added, "version": added["version"]}

    moved = client.put(address, json={**sent, "first_day": days_ahead(4)})
    shorter = client.put(address, json={**sent, "last_day": days_ahead(4)})

    assert moved.json()["code"] == "start_cannot_change"
    assert shorter.status_code == 200


def test_past_dates_leave_the_list(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _add(client, away(1, 2))
    later = date.fromisoformat(days_ahead(3))
    monkeypatch.setattr(preferences, "today", lambda _: later)

    assert _listed(client) == []
