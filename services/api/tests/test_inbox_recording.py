"""The inbox beside the recorded demo, all 13 steps (D7, "What the recording gives")."""

from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.settings import get_settings
from filamentry.printer.models import Attempt, Printer
from filamentry.printer.observer import Observation
from tests.test_printer_support import others, printer_settings, replay_requests

__all__ = ["others", "printer_settings", "replay_requests"]

pytestmark = [pytest.mark.postgres, pytest.mark.usefixtures("others", "replay_requests")]

type Factory = sessionmaker[Session]

BELL = [0, 0, 1, 1, 4, 5, 6, 6, 6, 7, 7, 7, 8]


def _play(factory: Factory, loop: Observation, steps: int) -> None:
    for _ in range(steps):
        loop.run(factory)


def _inbox(client: TestClient, **filters: Any) -> dict[str, Any]:
    answer = client.get("/api/v1/inbox", params=filters)
    assert answer.status_code == 200, answer.text
    page: dict[str, Any] = answer.json()

    return page


def _open(client: TestClient, title: str) -> dict[str, Any]:
    [row] = [row for row in _inbox(client)["items"] if row["title"] == title]
    opened: dict[str, Any] = client.get(f"/api/v1/inbox/{row['id']}").json()

    return opened


def _titles(page: dict[str, Any], group: str) -> list[str]:
    return [row["title"] for row in page["items"] if row["group"] == group]


def _mark(client: TestClient, rows: list[dict[str, Any]], *, seen: bool) -> dict[str, Any]:
    items = [{"id": row["id"], "periods": row["periods"]} for row in rows]
    answer = client.post("/api/v1/alerts/marks", json={"items": items, "seen": seen})
    assert answer.status_code == 200, answer.text
    marked: dict[str, Any] = answer.json()

    return marked


def test_the_bell_follows_every_step(session_factory: Factory, client: TestClient) -> None:
    loop = Observation()
    bell = []

    for _ in BELL:
        _play(session_factory, loop, 1)
        bell.append(client.get("/api/v1/alerts/summary").json()["new_count"])

    assert bell == BELL

    # A restart, which reads the whole recording again.
    with session_factory.begin() as session:
        for printer in session.scalars(select(Printer)):
            printer.provider_state = {}

    before = {row["id"]: row["periods"] for row in _inbox(client)["items"]}
    _play(session_factory, Observation(), len(BELL))

    assert client.get("/api/v1/alerts/summary").json()["new_count"] == BELL[-1]
    assert {row["id"]: row["periods"] for row in _inbox(client)["items"]} == before


def test_step_7_is_the_page_of_the_design(session_factory: Factory, client: TestClient) -> None:
    _play(session_factory, Observation(), 8)
    page = _inbox(client)

    assert (page["new_count"], page["to_look_at_count"], page["all_count"]) == (6, 2, 6)
    assert _titles(page, "large") == ["Possible loose strands"]
    # "To look at" first, then the newest; at the same time the newest record.
    assert _titles(page, "also") == [
        "Possible lifted corner",
        "No printer status for 10 min",
        "Expected finish moved from 19:16 to 19:05.",
        "Nozzle dropped 30 °C, to 205 °C",
    ]
    assert _titles(page, "closed") == ["No camera picture for 10 min"]

    rows = {row["title"]: row for row in page["items"]}
    assert all(row["is_new"] and row["is_today"] and row["is_demo"] for row in rows.values())
    assert rows["No printer status for 10 min"]["status"] == "back"
    assert rows["No printer status for 10 min"]["text"] == (
        "From 18:21 to 18:31. Back at 18:31, closes after 60 s without problems."
    )
    assert rows["Nozzle dropped 30 °C, to 205 °C"]["text"] == (
        "235 °C again. Back at 18:31, closes after 60 s without problems."
    )
    assert rows["Expected finish moved from 19:16 to 19:05."]["text"] == ""
    assert rows["No camera picture for 10 min"]["text"] == (
        "From 18:16 to 18:26. The print wasn't checked in that time."
    )
    assert rows["Possible loose strands"]["text"] == (
        "Loose strands above the part. Seen in two pictures, at 18:31 and 30 s later. "
        "From the demo recording. The printer still reports that it's printing."
    )


def test_the_strands_have_their_two_pictures(session_factory: Factory, client: TestClient) -> None:
    _play(session_factory, Observation(), 8)
    strands = _open(client, "Possible loose strands")

    assert [picture["score"] for picture in strands["pictures"]] == [0.83, 0.9]
    assert {picture["origin"] for picture in strands["pictures"]} == {"recording"}
    assert (strands["found_by"], strands["seen_in"]) == ("recording", 2)
    assert strands["pictures_kept_until"] is None
    assert strands["printer"]["percent"] == 48 and strands["printer"]["is_fresh"]
    shown = client.get(f"/api/v1/alerts/pictures/{strands['picture']['id']}")
    assert shown.status_code == 200 and shown.headers["content-type"].startswith("image/svg")

    # Seen in one picture only: the next one of the recording stands beside it.
    corner = _open(client, "Possible lifted corner")
    assert [picture["is_after_alert"] for picture in corner["pictures"]] == [False, True]


def test_looks_fine_closes_it_and_changes_nothing_else(
    session_factory: Factory, client: TestClient
) -> None:
    _play(session_factory, Observation(), 8)
    strands = _open(client, "Possible loose strands")
    client.post(f"/api/v1/alerts/{strands['id']}/answer", json={"answer": "dismissed"})
    page = _inbox(client)

    assert _titles(page, "large") == ["Possible lifted corner"]
    assert "Possible loose strands" in _titles(page, "closed")
    assert page["new_count"] == 5

    with session_factory() as session:
        assert session.get_one(Attempt, UUID(strands["attempt_id"])).state == "running"


def test_seen_at_step_7_and_lost_again_at_step_8(
    session_factory: Factory, client: TestClient
) -> None:
    loop = Observation()
    _play(session_factory, loop, 8)
    at_step_7 = _inbox(client)["items"]
    assert _mark(client, at_step_7, seen=True)["changed"] == 6

    _play(session_factory, loop, 1)
    page = _inbox(client)
    new = [row for row in page["items"] if row["is_new"]]

    assert page["new_count"] == 2
    assert {row["title"] for row in new} == {"No camera picture", "No printer status"}
    assert all(row["text"].startswith("Lost twice, now since 18:31.") for row in new)
    assert {row["periods"] for row in new} == {2}
    # Nothing says "still printing" while the status is lost.
    rows = {row["title"]: row for row in page["items"]}
    assert "At 18:31 the printer reported printing, 48 %." in rows["Possible loose strands"]["text"]
    assert rows["Expected finish moved from 19:16 to 19:05."]["text"].startswith(
        "Last known at 18:31."
    )
    dropped = rows["Nozzle dropped 30 °C, to 205 °C"]
    assert dropped["text"] == "235 °C in the last status, 18:31. Unknown since then."

    # The page of step 7 can't take away what it never showed.
    stale = _mark(client, at_step_7, seen=True)
    assert stale["changed"] == 0
    assert set(stale["left_alone"]) == {row["id"] for row in new}

    _play(session_factory, loop, 2)
    assert {row["title"] for row in _inbox(client)["items"]} >= {
        "No camera picture, twice",
        "No printer status, twice",
    }


def test_a_reported_failure_is_apart_from_what_the_camera_suspects(
    session_factory: Factory, client: TestClient
) -> None:
    _play(session_factory, Observation(), 10)
    failed = _open(client, "Two-tone label failed at 51 %")

    assert _titles(_inbox(client), "large") == [failed["title"]]
    assert failed["action"] == "note_result"
    assert failed["text"] == (
        "It failed at 51 %, before 18:36. The printer reported it at 18:36. "
        "How much filament it used is unknown."
    )
    assert failed["earlier_alert"]["title"] == "Possible loose strands"

    dropped = _open(client, "Nozzle dropped 30 °C, to 205 °C")
    assert dropped["status"] == "closed_by_itself"
    assert dropped["text"].endswith("The print has ended.")


def test_the_side_column_says_what_is_watched(session_factory: Factory, client: TestClient) -> None:
    _play(session_factory, Observation(), 8)
    client.put("/api/v1/alerts/kinds/camera", json={"muted": True, "version": 0})
    watched = client.get("/api/v1/inbox/watched").json()

    assert watched["printer"]["state"] == "printing"
    assert watched["camera"]["has_camera"] and watched["camera"]["is_fresh"]
    assert watched["detection"]["attempt_id"] is not None
    assert [one["kind"] for one in watched["muted"]] == ["camera"]


def test_without_a_printer_nothing_is_watched(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FILAMENTRY_REPLAY_URL")
    get_settings.cache_clear()
    watched = client.get("/api/v1/inbox/watched").json()

    assert (watched["printer"], watched["camera"]) == (None, None)
    assert watched["detection"] == {"is_on": False, "blocked_by": "no_printer", "attempt_id": None}


def test_detection_agrees_before_the_first_recorded_status(client: TestClient) -> None:
    page = client.get("/api/v1/ai/detection/page").json()
    watched = client.get("/api/v1/inbox/watched").json()

    assert page["source"] is None
    assert watched["detection"] == {"is_on": False, "blocked_by": "no_printer", "attempt_id": None}


def test_a_demo_alert_is_never_of_today_beside_another_source(
    session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _play(session_factory, Observation(), 8)
    assert all(row["is_today"] for row in _inbox(client)["items"])
    monkeypatch.delenv("FILAMENTRY_REPLAY_URL")
    get_settings.cache_clear()

    page = _inbox(client)
    assert page["total"] == 6
    assert not any(row["is_today"] for row in page["items"])
