"""One record for hours, planning and filament values: saving it and its rules."""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from tests.test_planner_settings_support import (
    SETTINGS,
    history,
    line,
    read,
    request_for,
    save,
    saved,
    undo,
)

pytestmark = pytest.mark.postgres


def test_nothing_is_filled_in_before_the_first_save(client: TestClient) -> None:
    settings = read(client)

    assert settings["weekday_hours"] is None
    assert settings["weekend_hours"] is None
    assert settings["hours_owner"] is None
    assert settings["sleep_hours"] == line("23:00", "07:00")
    assert (settings["finish_later_s"], settings["swap_time_s"]) == (1800, 900)
    assert (settings["extra_percent"], settings["extra_g"]) == ("8", "3")
    assert settings["weigh_old_after_days"] == 30
    assert settings["plan_effect"] is None


def test_filament_values_can_be_saved_while_hours_are_not_set(client: TestClient) -> None:
    result = saved(client, extra_percent="10.5", weigh_old_after_days=45)

    assert result["weekday_hours"] is None
    assert result["hours_owner"] is None
    assert result["extra_percent"] == "10.5"
    # It is stored with the spools.
    assert client.get("/api/v1/spools/settings").json()["weight_old_after_days"] == 45


def test_one_save_is_one_entry_and_a_repeat_adds_none(client: TestClient) -> None:
    key = str(uuid4())
    body = request_for(read(client), swap_time_s=1200, extra_percent="10")
    first = client.put(SETTINGS, json=body, headers={"Idempotency-Key": key}).json()
    again = client.put(SETTINGS, json=body, headers={"Idempotency-Key": key}).json()

    assert again["event_id"] == first["event_id"]
    assert again["version"] == first["version"]
    [entry] = history(client)
    assert entry["action"] == "settings.changed"
    assert set(entry["changes"]) == {"swap_time_s", "extra_percent"}


def test_saving_what_is_stored_already_changes_nothing(client: TestClient) -> None:
    first = saved(client, swap_time_s=600)
    second = saved(client)

    assert second["event_id"] is None
    assert second["version"] == first["version"]
    assert len(history(client)) == 1


def test_saved_hours_are_the_owners(client: TestClient) -> None:
    """Quick plan §2 distinguishes unspecified days from days with no availability."""
    weekend = [line("09:00", "23:00")]
    result = saved(client, weekend_hours=weekend)

    assert result["hours_owner"] == "owner"
    assert result["weekday_hours"] is None
    assert result["weekend_hours"] == weekend
    assert read(client)["weekday_hours"] is None

    empty = saved(client, weekday_hours=[])
    assert empty["hours_owner"] == "owner"
    assert empty["weekday_hours"] == []
    assert empty["weekend_hours"] == weekend
    assert read(client)["weekday_hours"] == []


def test_an_older_version_is_answered_with_what_is_there_now(client: TestClient) -> None:
    stale = read(client)
    saved(client, swap_time_s=600)
    response = client.put(SETTINGS, json=request_for(stale, swap_time_s=1200))

    assert response.status_code == 409
    problem = response.json()
    assert problem["code"] == "changed_elsewhere"
    assert problem["context"]["current"]["swap_time_s"] == 600
    assert problem["context"]["changed_by"] == "owner"
    assert problem["context"]["changed_at"]
    assert read(client)["swap_time_s"] == 600


@pytest.mark.parametrize(
    "allowed",
    [
        {
            "finish_later_s": 0,
            "swap_time_s": 0,
            "extra_percent": "0",
            "extra_g": "0",
            "weigh_old_after_days": 1,
        },
        {
            "finish_later_s": 240 * 60,
            "swap_time_s": 120 * 60,
            "extra_percent": "50",
            "extra_g": "50",
            "weigh_old_after_days": 365,
        },
    ],
)
def test_the_lowest_and_highest_values_are_kept(
    client: TestClient, allowed: dict[str, Any]
) -> None:
    saved(client, **allowed)

    settings = read(client)
    assert {field: settings[field] for field in allowed} == allowed


def _refused(client: TestClient, **changes: Any) -> tuple[str, str]:
    before = read(client)
    response = save(client, **changes)
    assert response.status_code == 422, response.text
    assert read(client) == before
    problem = response.json()

    return problem["code"], problem["errors"][0]["field"]


@pytest.mark.parametrize(
    ("changes", "code", "field"),
    [
        (
            {"weekday_hours": [line("18:00", "23:30")]},
            "asleep_at_end",
            "weekday_hours.0",
        ),
        (
            {"weekday_hours": [line("06:00", "08:00")]},
            "asleep_at_start",
            "weekday_hours.0",
        ),
        # Saturday into Sunday overlaps a different day's range and cannot be merged.
        (
            {
                "weekend_hours": [line("20:00", "02:00"), line("01:00", "03:00")],
                "sleep_hours": line("04:00", "10:00"),
            },
            "hours_overlap",
            "weekend_hours.1",
        ),
        ({"weekday_hours": [line("18:00", "18:00")]}, "same_start_and_end", "weekday_hours.0"),
        ({"weekday_hours": [line("24:00", "08:00")]}, "start_at_24", "weekday_hours.0"),
        ({"weekday_hours": [line("7", "08:00")]}, "invalid_time", "weekday_hours.0"),
        # Digits of another script.
        (
            {"weekday_hours": [line("\u0661\u0668:\u0660\u0660", "20:00")]},
            "invalid_time",
            "weekday_hours.0",
        ),
        ({"weekday_hours": [line("10:00", "11:00")] * 5}, "too_many_lines", "weekday_hours"),
        ({"sleep_hours": line("20:00", "12:30")}, "sleep_too_long", "sleep_hours"),
        ({"swap_time_s": 121 * 60}, "out_of_range", "swap_time_s"),
        ({"finish_later_s": 90}, "out_of_range", "finish_later_s"),
        ({"extra_percent": "8.25"}, "out_of_range", "extra_percent"),
        ({"extra_g": "-1"}, "out_of_range", "extra_g"),
        ({"weigh_old_after_days": 0}, "out_of_range", "weigh_old_after_days"),
    ],
)
def test_what_is_not_allowed_is_refused_and_stores_nothing(
    client: TestClient, changes: dict[str, Any], code: str, field: str
) -> None:
    assert _refused(client, **changes) == (code, field)


def test_equivalent_overlaps_merge_without_adding_availability(client: TestClient) -> None:
    """Quick plan §2 merges equivalent overlaps on the same days."""
    ranges = [line("09:00", "12:00"), line("11:00", "13:00")]
    merged = [line("09:00", "13:00")]
    result = saved(client, weekend_hours=ranges)
    assert result["weekend_hours"] == merged
    assert read(client)["weekend_hours"] == merged
    assert result["weekday_hours"] is None
    repeated = saved(client, weekend_hours=list(reversed(ranges)))
    assert repeated["version"] == result["version"]
    assert repeated["event_id"] is None
    [entry] = history(client)
    assert entry["changes"] == {"weekend_hours": {"from": None, "to": merged}}


# Sleep from 04:00 to 10:00 leaves room for hours past midnight.
LATE_SLEEP = line("04:00", "10:00")


@pytest.mark.parametrize(
    ("weekday", "weekend"),
    [
        # Friday past midnight runs into Saturday's line.
        ([line("20:00", "02:00")], [line("01:00", "03:00")]),
        # Sunday past midnight runs into Monday's.
        ([line("01:00", "03:00")], [line("20:00", "02:00")]),
    ],
)
def test_hours_are_compared_per_real_night(
    client: TestClient, weekday: list[dict[str, str]], weekend: list[dict[str, str]]
) -> None:
    refusal = _refused(client, sleep_hours=LATE_SLEEP, weekday_hours=weekday, weekend_hours=weekend)

    assert refusal[0] == "hours_overlap"


def test_midnight_is_an_end_and_hours_may_touch_the_night(client: TestClient) -> None:
    result = saved(
        client,
        sleep_hours=line("00:00", "07:00"),
        weekday_hours=[line("18:00", "24:00"), line("07:00", "08:00")],
    )

    assert result["weekday_hours"][0] == line("18:00", "24:00")


def test_sleep_hours_cannot_move_over_hours(client: TestClient) -> None:
    saved(client, weekday_hours=[line("18:00", "22:00")])

    assert _refused(client, sleep_hours=line("21:00", "05:00")) == (
        "sleep_over_hours",
        "sleep_hours",
    )


def test_removing_the_last_line_of_the_week_is_reversible(client: TestClient) -> None:
    """Quick plan §2 allows removing every swap range without assuming attendance."""
    weekday = [line("18:00", "22:00")]
    before = saved(client, weekday_hours=weekday)
    cleared = saved(client, weekday_hours=[], weekend_hours=[])
    assert cleared["version"] == before["version"] + 1
    assert cleared["hours_owner"] == "owner"
    stored = read(client)
    assert (stored["weekday_hours"], stored["weekend_hours"]) == ([], [])
    assert stored["sleep_hours"] == before["sleep_hours"]

    undo(client, cleared["event_id"])
    restored = read(client)
    assert (restored["weekday_hours"], restored["weekend_hours"]) == (weekday, None)
