"""Undo of a save, and the sample hours that come and go with the demo data."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.planner import service
from tests.test_planner_settings_support import (
    DATES,
    UNDO,
    away,
    history,
    line,
    read,
    saved,
    undo,
)

pytestmark = pytest.mark.postgres

SAMPLE_WEEKDAY = [line("07:00", "08:00"), line("18:00", "23:00")]
OWN_WEEKDAY = [line("19:00", "22:00")]


def _load_sample(factory: sessionmaker[Session]) -> None:
    with factory.begin() as session:
        service.load_sample_hours(session)


def _remove_sample(factory: sessionmaker[Session]) -> None:
    with factory.begin() as session:
        service.remove_sample_hours(session)


def test_one_undo_takes_back_the_whole_save_once(client: TestClient) -> None:
    first = saved(client, swap_time_s=1200, weigh_old_after_days=60)
    key = {"Idempotency-Key": str(uuid4())}
    address = f"{UNDO}/{first['event_id']}"
    done = client.post(address, headers=key).json()
    again = client.post(address, headers=key).json()

    settings = read(client)
    assert (settings["swap_time_s"], settings["weigh_old_after_days"]) == (900, 30)
    assert again == done
    assert client.post(address).json()["code"] == "already_undone"

    undo(client, done["event_id"])
    assert read(client)["swap_time_s"] == 1200
    assert [entry["action"] for entry in history(client)] == [
        "settings.put_back",
        "settings.undone",
        "settings.changed",
    ]


def test_a_value_saved_again_stands_in_the_way(client: TestClient) -> None:
    first = saved(client, swap_time_s=1200)
    saved(client, swap_time_s=600)

    preview = client.get(f"{UNDO}/{first['event_id']}")

    assert preview.json()["code"] == "cannot_be_undone"
    assert read(client)["swap_time_s"] == 600


def test_undo_never_puts_hours_into_the_sleep_hours(client: TestClient) -> None:
    saved(client, weekday_hours=[line("21:00", "22:00")])
    second = saved(client, weekday_hours=[line("18:00", "20:00")])
    saved(client, sleep_hours=line("20:30", "06:00"))

    response = client.post(f"{UNDO}/{second['event_id']}")

    assert response.json()["code"] == "cannot_be_undone"
    assert read(client)["weekday_hours"] == [line("18:00", "20:00")]


def test_undo_never_puts_the_night_over_days_at_home(client: TestClient) -> None:
    saved(client, sleep_hours=line("21:00", "05:00"))
    second = saved(client, sleep_hours=line("23:00", "07:00"))
    home = away(3, 4, kind="home", from_time="08:00", until_time="22:00")
    assert client.post(DATES, json=home).status_code == 201

    response = client.post(f"{UNDO}/{second['event_id']}")

    assert response.json()["code"] == "cannot_be_undone"
    assert read(client)["sleep_hours"] == line("23:00", "07:00")


def test_undoing_the_first_hours_gives_not_set(client: TestClient) -> None:
    first = saved(client, weekday_hours=OWN_WEEKDAY)

    undo(client, first["event_id"])

    settings = read(client)
    assert (settings["weekday_hours"], settings["weekend_hours"]) == (None, None)
    assert settings["hours_owner"] is None


def test_undoing_the_first_own_save_brings_the_sample_hours_back(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    _load_sample(session_factory)
    assert read(client)["hours_owner"] == "demo"
    first = saved(client, weekday_hours=OWN_WEEKDAY)

    undo(client, first["event_id"])

    settings = read(client)
    assert settings["weekday_hours"] == SAMPLE_WEEKDAY
    assert settings["hours_owner"] == "demo"


@pytest.mark.parametrize("loaded_again", [False, True])
def test_after_the_demo_was_removed_undo_never_gives_the_sample_hours(
    client: TestClient, session_factory: sessionmaker[Session], loaded_again: bool
) -> None:
    _load_sample(session_factory)
    first = saved(client, weekday_hours=OWN_WEEKDAY)
    _remove_sample(session_factory)

    if loaded_again:
        _load_sample(session_factory)

    assert read(client)["weekday_hours"] == OWN_WEEKDAY
    preview = client.get(f"{UNDO}/{first['event_id']}").json()
    assert preview["sample_hours_removed"] is True

    undo(client, first["event_id"])

    settings = read(client)
    assert (settings["weekday_hours"], settings["weekend_hours"]) == (None, None)
    assert settings["hours_owner"] is None


def test_the_demo_never_replaces_own_hours_and_takes_only_its_own_away(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    saved(client, weekday_hours=OWN_WEEKDAY)
    entries = len(history(client))

    with session_factory.begin() as session:
        assert service.load_sample_hours(session).own_hours_kept

    assert read(client)["weekday_hours"] == OWN_WEEKDAY

    with session_factory() as session:
        assert service.count_demo(session).sample_dates == 2

    _remove_sample(session_factory)

    with session_factory() as session:
        assert service.count_demo(session).sample_dates == 0

    assert read(client)["weekday_hours"] == OWN_WEEKDAY
    assert len(history(client)) == entries


def test_loading_twice_changes_nothing_and_removing_leaves_not_set(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    _load_sample(session_factory)
    loaded = read(client)
    _load_sample(session_factory)
    assert read(client) == loaded

    _remove_sample(session_factory)

    settings = read(client)
    assert (settings["weekday_hours"], settings["hours_owner"]) == (None, None)
