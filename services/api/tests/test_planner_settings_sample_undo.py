"""Undo and put back around the sample hours: they never come back, and own hours never get lost."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.planner import service
from filamentry.planner.demo_removal import SAMPLE_DATES
from tests.test_planner_settings_support import (
    DATES,
    SETTINGS,
    UNDO,
    line,
    read,
    request_for,
    saved,
    undo,
)

pytestmark = pytest.mark.postgres

OWN_WEEKDAY = [line("19:00", "22:00")]
OWN_WEEKEND = [line("10:00", "12:00")]
SAMPLE_WEEKEND = [line("09:00", "23:00")]
OWN_SLEEP = line("23:30", "06:30")


def _load_sample(factory: sessionmaker[Session]) -> None:
    with factory.begin() as session:
        service.load_sample_hours(session)


def _remove_sample(factory: sessionmaker[Session]) -> None:
    with factory.begin() as session:
        service.remove_sample_hours(session)


def _values(client: TestClient) -> dict[str, Any]:
    """The whole record, without what every write changes."""
    settings = read(client)

    return {
        name: value for name, value in settings.items() if name not in ("version", "updated_at")
    }


def _hours(client: TestClient) -> tuple[Any, Any, Any]:
    settings = read(client)

    return settings["weekday_hours"], settings["weekend_hours"], settings["hours_owner"]


NOT_SET = (None, None, None)


@pytest.mark.parametrize("own", [{"weekday_hours": OWN_WEEKDAY}, {"sleep_hours": OWN_SLEEP}])
def test_putting_back_returns_the_hours_that_the_undo_cleared(
    client: TestClient, session_factory: sessionmaker[Session], own: dict[str, Any]
) -> None:
    _load_sample(session_factory)
    entry = saved(client, **own)["event_id"]
    _remove_sample(session_factory)
    kept = _values(client)
    assert kept["weekend_hours"] == SAMPLE_WEEKEND

    # Twice: undoing what was put back clears them again.
    for _ in range(2):
        undone = undo(client, entry)
        assert _hours(client) == NOT_SET
        assert undone["sample_hours_removed"] is True

        entry = undo(client, undone["event_id"])["event_id"]
        assert _values(client) == kept


def test_putting_back_never_returns_sample_hours_that_left_with_the_demo(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    _load_sample(session_factory)
    first = saved(client, weekday_hours=OWN_WEEKDAY)
    undone = undo(client, first["event_id"])
    assert read(client)["hours_owner"] == "demo"
    _remove_sample(session_factory)

    undo(client, undone["event_id"])

    assert _hours(client) == (OWN_WEEKDAY, [], "owner")


@pytest.mark.parametrize("newest_first", [True, False])
def test_the_order_of_two_undos_makes_no_difference(
    client: TestClient, session_factory: sessionmaker[Session], newest_first: bool
) -> None:
    _load_sample(session_factory)
    entries = [
        saved(client, weekday_hours=OWN_WEEKDAY)["event_id"],
        saved(client, weekend_hours=OWN_WEEKEND)["event_id"],
    ]
    _remove_sample(session_factory)
    kept = _values(client)

    if newest_first:
        entries.reverse()

    undone = [undo(client, entry)["event_id"] for entry in entries]
    assert _hours(client) == NOT_SET

    for entry in reversed(undone):
        undo(client, entry)

    assert _values(client) == kept


@pytest.mark.parametrize("newest_first", [True, False])
def test_hours_kept_when_the_demo_left_are_earlier_hours_of_a_later_save(
    client: TestClient, session_factory: sessionmaker[Session], newest_first: bool
) -> None:
    _load_sample(session_factory)
    first = saved(client, weekday_hours=OWN_WEEKDAY)["event_id"]
    _remove_sample(session_factory)
    second = saved(client, weekend_hours=OWN_WEEKEND)["event_id"]

    if newest_first:
        undo(client, second)
        assert _hours(client) == (OWN_WEEKDAY, SAMPLE_WEEKEND, "owner")
        undo(client, first)
    else:
        undo(client, first)
        assert _hours(client) == ([], OWN_WEEKEND, "owner")
        undo(client, second)

    assert _hours(client) == NOT_SET


def test_removing_the_demo_leaves_the_version_of_own_hours(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    _load_sample(session_factory)
    saved(client, weekday_hours=OWN_WEEKDAY)
    open_page = read(client)

    _remove_sample(session_factory)

    assert read(client) == open_page
    response = client.put(SETTINGS, json=request_for(open_page, swap_time_s=600))
    assert response.status_code == 200


def test_sample_dates_that_are_gone_do_not_come_back(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    _load_sample(session_factory)
    date_id = next(iter(SAMPLE_DATES))
    removed = client.delete(f"{DATES}/{date_id}").json()
    _remove_sample(session_factory)

    preview = client.get(f"{UNDO}/{removed['event_id']}").json()

    assert preview["sample_dates_removed"] is True
    assert preview["changes"]["dates"]["to"] is None
