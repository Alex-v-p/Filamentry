"""The one reason that a refused undo of hours or dates gives, with its facts (D9, "Undo")."""

from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.test_planner_settings_support import (
    DATES,
    UNDO,
    away,
    days_ahead,
    line,
    read,
    saved,
    undo,
)

pytestmark = pytest.mark.postgres


def refusal(client: TestClient, event_id: str) -> dict[str, Any]:
    """The reason and facts of the refusal. The preview and the undo agree."""
    preview = client.get(f"{UNDO}/{event_id}").json()
    done = client.post(f"{UNDO}/{event_id}").json()
    assert preview["code"] == done["code"] == "cannot_be_undone"
    assert preview["context"] == done["context"]

    context: dict[str, Any] = done["context"]

    return context


def added(client: TestClient, **dates: Any) -> dict[str, Any]:
    response = client.post(DATES, json=away(**dates))
    assert response.status_code == 201, response.text

    created: dict[str, Any] = response.json()

    return created


def removed(client: TestClient, dates: dict[str, Any]) -> str:
    response = client.delete(f"{DATES}/{dates['id']}", params={"version": dates["version"]})
    assert response.status_code == 200, response.text

    event_id: str = response.json()["event_id"]

    return event_id


def home(first: int, last: int, start: str = "08:00", end: str = "22:00") -> dict[str, Any]:
    return {"first": first, "last": last, "kind": "home", "from_time": start, "until_time": end}


def days_to_a_weekday() -> int:
    """How far ahead the first pair of weekdays starts, so that no weekend hours play a part."""
    return next(days for days in range(2, 9) if date.fromisoformat(days_ahead(days)).weekday() < 3)


def test_no_time_left_for_a_swap_is_a_valid_undo(client: TestClient) -> None:
    """Quick plan §2 allows clearing hours. Preview and Undo must agree on exactly what goes."""
    saved(client, weekday_hours=[line("18:00", "22:00")])
    weekend = [line("10:00", "12:00")]
    second = saved(client, weekend_hours=weekend)
    saved(client, weekday_hours=[])
    before = read(client)
    preview = client.get(f"{UNDO}/{second['event_id']}")
    assert preview.status_code == 200
    assert preview.json()["changes"] == {"weekend_hours": {"from": weekend, "to": None}}
    assert read(client) == before

    done = undo(client, second["event_id"])
    assert done["changes"] == preview.json()["changes"]
    assert done["detail"] == preview.json()["detail"]
    cleared = read(client)
    assert (cleared["weekday_hours"], cleared["weekend_hours"]) == ([], None)

    # An owner edit after Undo must still prevent putting the old hours over it.
    saved(client, weekend_hours=[line("13:00", "15:00")])
    newer = read(client)
    assert refusal(client, done["event_id"])["reason"] == "changed_since"
    assert read(client) == newer


def test_hours_now_in_the_sleep_hours_come_before_an_overlap(client: TestClient) -> None:
    saved(client, weekend_hours=[line("21:00", "22:00")])
    second = saved(client, weekend_hours=[line("10:00", "12:00")])
    saved(client, weekend_hours=[line("10:00", "12:00")], sleep_hours=line("20:30", "06:00"))

    assert refusal(client, second["event_id"]) == {"reason": "in_sleep_hours"}


def test_a_value_changed_again_comes_before_the_rules(client: TestClient) -> None:
    saved(client, weekday_hours=[line("21:00", "22:00")])
    second = saved(client, weekday_hours=[line("18:00", "20:00")])
    saved(client, weekday_hours=[line("17:00", "19:00")])
    saved(client, sleep_hours=line("20:30", "06:00"))

    assert refusal(client, second["event_id"])["reason"] == "changed_since"


def test_sleep_hours_over_the_swap_hours_name_the_first_day(client: TestClient) -> None:
    saved(client, sleep_hours=line("20:00", "06:00"))
    second = saved(client, sleep_hours=line("23:00", "07:00"))
    saved(client, weekend_hours=[line("20:30", "22:00")])

    saturday = 5
    assert refusal(client, second["event_id"]) == {
        "reason": "swap_hours_in_sleep",
        "day": saturday,
    }


def test_sleep_hours_over_days_at_home_name_the_day(client: TestClient) -> None:
    saved(client, sleep_hours=line("21:00", "05:00"))
    second = saved(client, sleep_hours=line("23:00", "07:00"))
    added(client, **home(3, 4))

    assert refusal(client, second["event_id"]) == {
        "reason": "overlaps_day_at_home",
        "date": days_ahead(3),
    }


def test_weekly_hours_over_the_night_of_a_day_at_home(client: TestClient) -> None:
    saved(client, sleep_hours=line("03:00", "07:00"))
    saved(client, weekday_hours=[line("00:00", "02:00")])
    second = saved(client, weekday_hours=[line("08:00", "09:00")])
    first = days_to_a_weekday()
    added(client, **home(first, first, "18:00", "01:00"))

    assert refusal(client, second["event_id"]) == {
        "reason": "overlaps_day_at_home",
        "date": days_ahead(first),
    }


def test_weekly_hours_that_overlap_others_set_since(client: TestClient) -> None:
    saved(client, sleep_hours=line("03:00", "07:00"))
    saved(client, weekend_hours=[line("00:00", "02:00")])
    second = saved(client, weekend_hours=[line("10:00", "12:00")])
    # Past midnight of Friday into Saturday, where the earlier weekend line would come back.
    saved(client, weekday_hours=[line("23:00", "01:00")])

    assert refusal(client, second["event_id"]) == {"reason": "overlaps_other_hours"}


def test_dates_over_a_day_at_home_name_it(client: TestClient) -> None:
    removal = removed(client, added(client, **home(5, 6)))
    added(client, **home(6, 7))

    assert refusal(client, removal) == {
        "reason": "overlaps_day_at_home",
        "date": days_ahead(6),
    }


def test_dates_over_other_dates_away(client: TestClient) -> None:
    removal = removed(client, added(client, first=5, last=6))
    added(client, first=6, last=7)

    assert refusal(client, removal) == {"reason": "overlaps_other_hours"}


def test_days_at_home_in_the_present_sleep_hours(client: TestClient) -> None:
    removal = removed(client, added(client, **home(5, 6)))
    saved(client, sleep_hours=line("20:00", "06:00"))

    assert refusal(client, removal) == {"reason": "in_sleep_hours"}
