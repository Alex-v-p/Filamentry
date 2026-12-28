"""The Filament routes over HTTP: keys, answers and refusals (T5.1, C34, A24)."""

from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.models import Attempt, Printer
from tests.filament_scene import Scene, at, empty_scene, enclosure_scene, follow

pytestmark = pytest.mark.postgres

URL = "/api/v1/filament"


@pytest.fixture
def ids(session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """The spools by name, and the printer."""
    follow(monkeypatch)

    with session_factory.begin() as session:
        scene = enclosure_scene(session)

        return {
            **{name: str(spool_id) for name, spool_id in scene.spools.items()},
            "printer": str(scene.slots_id),
        }


def keyed(key: str | None = None) -> dict[str, str]:
    return {"Idempotency-Key": key or str(uuid4())}


def on_spool(client: TestClient, spool_id: str) -> Any:
    return client.get(f"{URL}/spools/{spool_id}").json()["amount"]["net_g"]


def test_the_page_gives_grams_as_text_and_counts(client: TestClient, ids: dict[str, str]) -> None:
    answer = client.get(URL, params={"q": "b02"})

    assert answer.status_code == 200
    [row] = answer.json()["items"]
    assert (row["amount"]["net_g"], row["amount"]["free_g"]) == ("158", "8")
    assert client.get(URL, params={"colour": ["White", "Black"]}).json()["total"] == 4


def test_c3_c34_pressing_save_twice_weighs_once(client: TestClient, ids: dict[str, str]) -> None:
    url = f"{URL}/spools/{ids['Black B']}/weigh-ins"
    key = str(uuid4())
    first = client.post(url, json={"gross_g": "356"}, headers=keyed(key))
    again = client.post(url, json={"gross_g": "356"}, headers=keyed(key))

    assert (first.status_code, first.json()) == (201, again.json())
    history = client.get(f"{URL}/spools/{ids['Black B']}/history").json()
    assert history["total"] == 2

    # What was saved is found by its key, and another weight is a weighing of its own.
    outcome = client.post(f"/api/v1/system/saves/{key}/outcome").json()
    assert outcome["state"] == "done"
    client.post(url, json={"gross_g": "352"}, headers=keyed())
    assert on_spool(client, ids["Black B"]) == "151"


def test_another_question_answers_409_with_the_new_preview(
    client: TestClient, session_factory: sessionmaker[Session], ids: dict[str, str]
) -> None:
    url = f"{URL}/spools/{ids['Black A']}/weigh-ins"
    assert client.post(f"{url}/preview", json={"gross_g": "388"}).json()["question"] is None

    with session_factory.begin() as session:
        printer = session.scalars(select(Printer)).one()
        Scene(session, printer).start_print("Two-tone label", 1, 2)

    refused = client.post(url, json={"gross_g": "388"}, headers=keyed())
    problem = refused.json()

    assert (refused.status_code, problem["code"]) == (409, "question_changed")
    assert problem["context"]["preview"]["question"] == "print_running"
    assert problem["about_key"] is True
    assert on_spool(client, ids["Black A"]) == "192"


def test_t5_a_spool_in_two_slots_is_refused_until_it_is_moved(
    client: TestClient, ids: dict[str, str]
) -> None:
    change = {
        "printer_id": ids["printer"],
        "slot_kind": "feeder",
        "channel": 1,
        "content": "spool",
        "spool_id": ids["White"],
    }
    refused = client.put(f"{URL}/slots", json=change, headers=keyed())
    assert (refused.status_code, refused.json()["code"]) == (409, "spool_in_other_slot")

    moved = client.put(f"{URL}/slots", json={**change, "move": True}, headers=keyed()).json()
    assert moved["left"] == {"slot_kind": "feeder", "channel": 2}

    undone = client.post(f"{URL}/undo/{moved['event_id']}", json={}, headers=keyed())
    assert undone.status_code == 200
    slots = client.get(f"{URL}/slots").json()["slots"]
    assert [slot["spool"] and slot["spool"]["label"] for slot in slots] == [
        "Black A",
        "White",
        None,
        None,
    ]


def test_i442_a_sample_spool_stays_held_after_an_unconfirmed_print(
    client: TestClient, session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    follow(monkeypatch, is_demo=True)

    with session_factory.begin() as session:
        demo = empty_scene(session, is_demo=True)
        spool_id = demo.add("Black A", 192)
        demo.load(1, "Black A")
        label_id = demo.start_print("Two-tone label", 1).id
        demo.report_status(PrinterStatus.PRINTING, at("18:16"))

    weighing = {
        "gross_g": "392",
        "when": "after_start",
        "seen_question": "print_running",
        "seen_attempt_id": str(label_id),
    }
    saved = client.post(f"{URL}/spools/{spool_id}/weigh-ins", json=weighing, headers=keyed())
    assert saved.status_code == 201, saved.text

    with session_factory.begin() as session:
        printer = session.scalars(select(Printer)).one()
        printer.last_observed_at = printer.clock_at = at("18:36")
        Scene(session, printer).end(session.get_one(Attempt, label_id), "18:36")

    amount = client.get(f"{URL}/spools/{spool_id}").json()["amount"]

    assert (amount["net_g"], amount["new_plates_g"]) == ("192", "0")


@pytest.mark.parametrize(
    "body",
    [
        {"content": "spool"},
        {"content": "empty", "spool_id": str(uuid4())},
        {"content": "empty", "slot_kind": "unknown"},
    ],
)
def test_a_slot_change_that_makes_no_sense_is_refused(
    client: TestClient, ids: dict[str, str], body: dict[str, str]
) -> None:
    change = {"printer_id": ids["printer"], "slot_kind": "feeder", "channel": 1, **body}

    assert client.put(f"{URL}/slots", json=change, headers=keyed()).status_code == 422


@pytest.mark.parametrize("grams", ["10000", "12.345", "-1"])
def test_grams_outside_the_limits_are_refused(
    client: TestClient, ids: dict[str, str], grams: str
) -> None:
    url = f"{URL}/spools/{ids['Black B']}/weigh-ins/preview"

    assert client.post(url, json={"gross_g": grams}).status_code == 422


@pytest.mark.parametrize("path", ["weigh-ins", "weigh-ins/preview"])
def test_a_wrong_number_needs_the_grams_and_not_a_weight(
    client: TestClient, ids: dict[str, str], path: str
) -> None:
    body = {"gross_g": "356", "corrects_amount": True}
    refused = client.post(f"{URL}/spools/{ids['Black A']}/{path}", json=body)

    assert (refused.status_code, refused.json()["code"]) == (422, "grams_needed")
    assert on_spool(client, ids["Black A"]) == "192"


def test_the_next_spool_and_labels(client: TestClient, ids: dict[str, str]) -> None:
    assert client.get(f"{URL}/weigh/next").json() == {"spool": None}

    printed = client.post(
        f"{URL}/labels/printed", json={"spool_ids": [ids["White"]]}, headers=keyed()
    )
    assert printed.status_code == 200
    spool = client.get(f"/api/v1/spools/{ids['White']}").json()
    assert spool["label_printed_at"] is not None


def test_an_unknown_spool_is_not_found(client: TestClient, ids: dict[str, str]) -> None:
    assert client.get(f"{URL}/spools/{uuid4()}").status_code == 404
