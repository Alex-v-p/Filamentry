"""The two wishes of the planner's rules page, and since when the owner wants no small leftovers.

"Avoid small leftovers" goes before the accepted plan only when the owner switched it on after that
plan was made (D5, order of what counts).
"""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.planner import preferences, service
from tests.test_planner_settings_support import (
    SETTINGS,
    history,
    read,
    request_for,
    saved,
    undo,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def goes_first(session_factory: sessionmaker[Session]) -> Any:
    """Whether the wish goes before an accepted plan that was made with this version."""

    def ask(made_with_version: int | None) -> bool:
        with session_factory() as session:
            return preferences.leftovers_go_first(session, made_with_version)

    return ask


def _version(client: TestClient) -> int:
    version: int = read(client)["version"]

    return version


def _switched_on(client: TestClient) -> dict[str, Any]:
    """Off and on again, like the owner does in criterion 72. Gives the save that turned it on."""
    saved(client, avoid_leftovers=False)

    return saved(client, avoid_leftovers=True)


def test_both_wishes_start_switched_on(client: TestClient) -> None:
    settings = read(client)

    assert (settings["fewer_loads"], settings["avoid_leftovers"]) == (True, True)


@pytest.mark.parametrize("wish", ["fewer_loads", "avoid_leftovers"])
def test_a_wish_is_saved_undone_and_in_the_history(client: TestClient, wish: str) -> None:
    done = saved(client, **{wish: False})

    assert read(client)[wish] is False
    [entry] = history(client)
    assert entry["changes"][wish] == {"from": True, "to": False}

    undo(client, done["event_id"])
    assert read(client)[wish] is True


def test_a_page_without_the_wishes_leaves_them_alone(client: TestClient) -> None:
    saved(client, fewer_loads=False, avoid_leftovers=False)
    body = request_for(read(client), swap_time_s=1200)
    del body["fewer_loads"], body["avoid_leftovers"]
    response = client.put(SETTINGS, json=body, headers={"Idempotency-Key": str(uuid4())})

    assert response.status_code == 200
    settings = read(client)
    assert (settings["fewer_loads"], settings["avoid_leftovers"]) == (False, False)


def test_the_default_is_not_switching_it_on(client: TestClient, goes_first: Any) -> None:
    made_with = _version(client)
    assert not goes_first(made_with)

    saved(client, swap_time_s=1200)
    assert not goes_first(made_with)


def test_loading_the_sample_data_is_not_switching_it_on(
    client: TestClient, session_factory: sessionmaker[Session], goes_first: Any
) -> None:
    made_with = _version(client)

    with session_factory.begin() as session:
        service.load_sample_hours(session)

    assert _version(client) != made_with
    assert not goes_first(made_with)


def test_switching_it_on_counts_for_plans_made_before(client: TestClient, goes_first: Any) -> None:
    made_with = _version(client)
    saved(client, avoid_leftovers=False)
    made_while_off = _version(client)
    assert not goes_first(made_with)

    saved(client, avoid_leftovers=True)
    made_after = _version(client)

    assert goes_first(made_with)
    assert goes_first(made_while_off)
    # Accepting a plan that was made with the wish on ends it, whatever is saved later.
    assert not goes_first(made_after)
    saved(client, swap_time_s=1200)
    assert goes_first(made_with)
    assert not goes_first(made_after)


def test_without_an_accepted_plan_nothing_has_to_go_first(
    client: TestClient, goes_first: Any
) -> None:
    _switched_on(client)

    assert not goes_first(None)


def test_saving_it_unchanged_is_not_switching_it_on(client: TestClient, goes_first: Any) -> None:
    _switched_on(client)
    made_with = _version(client)

    saved(client, avoid_leftovers=True)
    saved(client, avoid_leftovers=True, swap_time_s=1200)

    assert not goes_first(made_with)


def test_a_repeated_save_is_not_switching_it_on_again(client: TestClient, goes_first: Any) -> None:
    saved(client, avoid_leftovers=False)
    body = request_for(read(client), avoid_leftovers=True)
    key = {"Idempotency-Key": str(uuid4())}
    first = client.put(SETTINGS, json=body, headers=key).json()
    made_with = _version(client)

    again = client.put(SETTINGS, json=body, headers=key).json()

    assert again["event_id"] == first["event_id"]
    assert not goes_first(made_with)


def test_undoing_the_switch_off_is_not_switching_it_on(client: TestClient, goes_first: Any) -> None:
    made_with = _version(client)
    switched_off = saved(client, avoid_leftovers=False)

    undo(client, switched_off["event_id"])

    assert read(client)["avoid_leftovers"] is True
    assert not goes_first(made_with)


def test_undoing_the_switch_off_keeps_an_earlier_switch_on(
    client: TestClient, goes_first: Any
) -> None:
    made_before = _version(client)
    _switched_on(client)
    made_after = _version(client)
    switched_off = saved(client, avoid_leftovers=False)
    assert not goes_first(made_before)

    undo(client, switched_off["event_id"])

    assert goes_first(made_before)
    assert not goes_first(made_after)


def test_putting_the_switch_on_back_keeps_its_first_moment(
    client: TestClient, goes_first: Any
) -> None:
    made_before = _version(client)
    switched_on = _switched_on(client)
    made_after = _version(client)

    undone = undo(client, switched_on["event_id"])
    assert not goes_first(made_before)
    undo(client, undone["event_id"])

    assert goes_first(made_before)
    assert not goes_first(made_after)


def test_undoing_another_setting_leaves_the_switch_on_alone(
    client: TestClient, goes_first: Any
) -> None:
    made_before = _version(client)
    _switched_on(client)
    made_after = _version(client)
    other = saved(client, swap_time_s=1200)

    undo(client, other["event_id"])

    assert goes_first(made_before)
    assert not goes_first(made_after)
