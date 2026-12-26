"""The list of the Activity page: 7 days at a time, totals, what is new, and who did how much."""

from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from filamentry.activity import days
from filamentry.activity.contracts import (
    APP,
    OWNER,
    ActivityEvent,
    ActivityOutcome,
    Actor,
    ActorType,
    LinkedItem,
)
from filamentry.core.ids import new_id
from tests.test_activity_history_support import ACTIVITY, Factory, ask, record, utc

pytestmark = pytest.mark.postgres

WEIGHED = ActivityEvent(OWNER, "spool.weighed", "spool", new_id(), "Weighed White.")


def _at(moment: str, **changes: Any) -> ActivityEvent:
    return replace(WEIGHED, occurred_at=utc(moment), **changes)


def _days(answer: Any) -> dict[str, int]:
    return {one["day"]: len(one["groups"]) for one in answer["days"]}


def _all_parts(client: TestClient, **filters: Any) -> list[Any]:
    parts = [ask(client, "/days", **filters)]

    while parts[-1]["older"] is not None:
        parts.append(ask(client, "/days", before=parts[-1]["older"], **filters))

    return parts


def test_seven_days_are_counted_back_from_the_newest_that_is_left(
    client: TestClient, session_factory: Factory
) -> None:
    for moment in (
        "2026-01-15T17:00",
        # Already the 16th in Brussels.
        "2026-01-15T23:30",
        # The 10th there, the last of the seven days; a moment earlier is the 9th.
        "2026-01-09T23:00",
        "2026-01-09T22:59",
        # A gap of a month doesn't give an empty part.
        "2025-12-02T08:00",
    ):
        record(session_factory, _at(moment))

    parts = _all_parts(client)

    assert [_days(part) for part in parts] == [
        {"2026-01-16": 1, "2026-01-15": 1, "2026-01-10": 1},
        {"2026-01-09": 1},
        {"2025-12-02": 1},
    ]
    assert {part["totals"]["total"] for part in parts} == {5}
    assert (
        utc("2025-12-02T08:00")
        .isoformat()
        .startswith(parts[0]["totals"]["oldest_at"].removesuffix("Z"))
    )


def test_a_day_that_is_cut_in_two_goes_on_in_the_next_part(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(days, "GROUPS_AT_A_TIME", 2)
    # Three at the very same moment: the place in the list tells them apart.
    ids = [record(session_factory, _at("2026-01-15T17:00"))[0] for _ in range(5)]

    parts = _all_parts(client)

    assert [_days(part) for part in parts] == [{"2026-01-15": number} for number in (2, 2, 1)]
    shown = [
        step["id"]
        for part in parts
        for day in part["days"]
        for group in day["groups"]
        for step in group["steps"]
    ]
    assert sorted(shown) == sorted(map(str, ids))


def test_groups_count_as_one_and_those_with_a_sample_step_apart(
    client: TestClient, session_factory: Factory
) -> None:
    record(session_factory, WEIGHED, replace(WEIGHED, sample=True))
    record(session_factory, WEIGHED, WEIGHED)
    record(session_factory, replace(WEIGHED, action="auth.signed_in", target_type="account"))

    everything = ask(client, "/days")
    [group, *_] = [
        group for day in everything["days"] for group in day["groups"] if group["sample"]
    ]

    assert (everything["totals"]["total"], everything["totals"]["sample_total"]) == (3, 1)
    assert group["step_count"] == 2
    assert ask(client, "/days", topic="filament")["totals"]["total"] == 2


def test_an_empty_history_has_no_days(client: TestClient, session_factory: Factory) -> None:
    assert ask(client, "/days") == {
        "days": [],
        "older": None,
        "totals": {
            "total": 0,
            "sample_total": 0,
            "oldest_at": None,
            "newest_recorded_at": None,
        },
    }


@pytest.mark.parametrize("before", ["", "~", "2026-01-15~x", "9~x", "2026-01-15T17:00:00Z~"])
def test_an_impossible_place_in_the_list_is_refused(
    client: TestClient, session_factory: Factory, before: str
) -> None:
    assert client.get(f"{ACTIVITY}/days", params={"before": before}).status_code == 422


# --- New entries ----------------------------------------------------------------------------------


def test_new_is_what_was_written_since_whatever_time_it_shows(
    client: TestClient, session_factory: Factory
) -> None:
    record(session_factory, _at("2026-01-15T17:00"))
    loaded = ask(client, "/days")["totals"]["newest_recorded_at"]

    assert ask(client, "/new", recorded_after=loaded)["count"] == 0

    [late] = record(session_factory, _at("2025-12-01T08:00"))
    new = ask(client, "/new", recorded_after=loaded)

    assert new["count"] == 1
    assert [step["id"] for step in new["groups"][0]["steps"]] == [str(late)]
    assert new["totals"]["total"] == 2
    # From here on it isn't new any more.
    again = new["totals"]["newest_recorded_at"]
    assert ask(client, "/new", recorded_after=again)["count"] == 0


def test_a_step_that_is_added_later_makes_its_group_new(
    client: TestClient, session_factory: Factory
) -> None:
    task = str(new_id())
    record(session_factory, WEIGHED, task=task)
    loaded = ask(client, "/days")["totals"]["newest_recorded_at"]
    record(session_factory, WEIGHED, task=task)

    new = ask(client, "/new", recorded_after=loaded)

    assert (new["count"], new["groups"][0]["step_count"], new["totals"]["total"]) == (1, 2, 1)


def test_new_follows_the_filters_and_an_empty_history_has_no_moment(
    client: TestClient, session_factory: Factory
) -> None:
    record(session_factory, WEIGHED)

    assert ask(client, "/new")["count"] == 1
    assert ask(client, "/new", topic="plans")["count"] == 0


# --- Who, and the menu under the search field -----------------------------------------------------


def test_the_numbers_behind_who_are_what_choosing_it_shows(
    client: TestClient, session_factory: Factory
) -> None:
    by_ai = replace(WEIGHED, actor=Actor(ActorType.AI, "ai-node"))
    failed = replace(WEIGHED, actor=APP, outcome=ActivityOutcome.FAILED)
    record(session_factory, WEIGHED, by_ai)
    record(session_factory, WEIGHED)
    record(session_factory, failed)

    def counts(**filters: Any) -> dict[str, int]:
        choices = ask(client, "/choices", **filters)["actor_types"]

        return {one["actor_type"]: one["count"] for one in choices}

    everyone = {"owner": 2, "app": 1, "connector": 0, "ai": 1}

    assert counts() == everyone
    # Its own filter doesn't count, the others do.
    assert counts(actor_type="ai") == everyone
    assert counts(result="failed") == {"owner": 0, "app": 1, "connector": 0, "ai": 0}

    for actor_type, count in everyone.items():
        assert ask(client, "/days", actor_type=actor_type)["totals"]["total"] == count


def test_things_are_found_by_name_and_code_with_their_newest_name(
    client: TestClient, session_factory: Factory
) -> None:
    white, comb = new_id(), new_id()

    def about(kind: str, item: Any, name: str, moment: str, code: str | None = None) -> None:
        linked = LinkedItem(kind, item, name, code=code)
        record(session_factory, _at(moment, target_type=kind, target_id=item, items=(linked,)))

    about("spool", white, "White", "2026-01-13T10:00", "W-02")
    about("model", comb, "Comb 100%", "2026-01-14T10:00")
    about("model", comb, "Cable comb", "2026-01-15T10:00")

    def found(text: str) -> list[tuple[str, str]]:
        return [(one["name"], one["id"]) for one in ask(client, "/suggestions", text=text)]

    assert found("w-02") == [("White", str(white))]
    # Under the name it had, too. A typed % is a character.
    assert found("100%") == [("Cable comb", str(comb))]
    assert found("%%") == []
    assert client.get(f"{ACTIVITY}/suggestions", params={"text": "w"}).status_code == 422


def test_at_most_five_things_are_suggested_the_last_mentioned_first(
    client: TestClient, session_factory: Factory
) -> None:
    start = utc("2026-01-15T10:00")

    for number in range(7):
        item = LinkedItem("model", new_id(), f"Clip {number}")
        record(
            session_factory,
            replace(
                WEIGHED,
                target_type="model",
                target_id=item.id,
                items=(item,),
                occurred_at=start + timedelta(minutes=number),
            ),
        )

    names = [one["name"] for one in ask(client, "/suggestions", text="CLIP")]

    assert names == ["Clip 6", "Clip 5", "Clip 4", "Clip 3", "Clip 2"]
