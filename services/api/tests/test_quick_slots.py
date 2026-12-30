"""Quick slot placements and delayed, versioned review against synthetic stock."""

from decimal import Decimal
from typing import cast
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.idempotency import fingerprint
from filamentry.core.undo import UndoRegistry
from filamentry.filament.schemas_slots import SlotChangeRequest
from filamentry.filament.slot_review.reviews import KEPT
from filamentry.printer.models import Attempt, Printer
from filamentry.spools import service as spools
from tests.filament_scene import Scene, at, empty_scene, follow

pytestmark = pytest.mark.postgres
URL = "/api/v1/filament"


@pytest.fixture(autouse=True)
def _followed(monkeypatch: pytest.MonkeyPatch) -> None:
    follow(monkeypatch)


def key() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid4())}


@pytest.fixture
def late_swap(session_factory: sessionmaker[Session]) -> tuple[dict[str, object], UUID, UUID]:
    with session_factory.begin() as session:
        scene = empty_scene(session)
        old = scene.add("Black A", 100)
        new = scene.add("Black B", 100)
        scene.load(1, "Black A")
        attempt = scene.end(scene.start_print("Test clip", 1))
        scene.confirm(attempt, {"Black A": "24"})

        return (
            {
                "printer_id": str(scene.slots_id),
                "slot_kind": "feeder",
                "channel": 1,
                "content": "spool",
                "spool_id": str(new),
                "since": at("18:00").isoformat(),
            },
            old,
            new,
        )


def save_swap(client: TestClient, body: dict[str, object]) -> dict[str, object]:
    saved = client.put(f"{URL}/slots", json=body, headers=key())
    assert saved.status_code == 200, saved.text
    return cast(dict[str, object], saved.json())


def reviews(client: TestClient) -> list[dict[str, object]]:
    reply = client.get(f"{URL}/slot-reviews")
    assert reply.status_code == 200, reply.text
    return cast(list[dict[str, object]], reply.json())


def answer_body(review: dict[str, object], decision: str) -> dict[str, object]:
    return {
        "attempt_id": review["attempt_id"],
        "settlement_number": review["settlement_number"],
        "decision": decision,
    }


def balances(
    factory: sessionmaker[Session], old: UUID, new: UUID
) -> tuple[Decimal | None, Decimal | None]:
    with factory() as session:
        stock = spools.free_filament(session, [old, new])
        return stock[old].net_g, stock[new].net_g


def test_scene_9_later_reload_move_replay_and_undo_preserve_total(
    client: TestClient,
    session_factory: sessionmaker[Session],
    late_swap: tuple[dict[str, object], UUID, UUID],
) -> None:
    body, old, new = late_swap
    saved = save_swap(client, body)
    assert balances(session_factory, old, new) == (Decimal(76), Decimal(100))
    [review] = reviews(client)
    assert review["slot_event_id"] == saved["event_id"]
    assert review["started_at"]
    attempt_id = review["attempt_id"]
    form = client.get(f"/api/v1/printer/attempts/{attempt_id}/form").json()
    assert [row["review_id"] for row in form["reviews"]] == [review["review_id"]]
    assert client.get(f"{URL}/slot-reviews", params={"attempt_id": str(uuid4())}).json() == []
    assert Decimal(str(review["grams"])) == 24
    assert review["from_spool_id"] == str(old)
    assert review["to_spool_id"] == str(new)
    path = f"{URL}/slot-reviews/{review['review_id']}/answer"

    later = client.post(path, json=answer_body(review, "later"), headers=key())
    assert later.status_code == 200, later.text
    assert reviews(client) == [review]

    replay = key()
    move = answer_body(review, "move")
    moved = client.post(path, json=move, headers=replay)
    assert moved.status_code == 200, moved.text
    assert moved.json()["moved"] == [review["attempt_id"]]
    assert client.post(path, json=move, headers=replay).json() == moved.json()
    assert balances(session_factory, old, new) == (Decimal(100), Decimal(76))
    assert reviews(client) == []

    assert client.get(f"/api/v1/printer/attempts/{attempt_id}/form").json()["reviews"] == []
    assert len({saved["event_id"], *moved.json()["event_ids"]}) == 2
    [event] = moved.json()["event_ids"]
    assert client.post(f"{URL}/undo/{event}", json={}, headers=key()).status_code == 200
    assert balances(session_factory, old, new) == (Decimal(76), Decimal(100))
    assert [row["review_id"] for row in reviews(client)] == [review["review_id"]]
    assert client.post(f"{URL}/undo/{saved['event_id']}", json={}, headers=key()).status_code == 200
    assert reviews(client) == []


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"attempt_id": str(uuid4())}, "slot_review_changed"),
        ({"settlement_number": 999}, "slot_review_changed"),
        ({"to_spool_id": str(uuid4())}, "slot_review_destination"),
        ({"grams": "1"}, "slot_review_whole"),
        ({"decision": "split", "grams": "1"}, "slot_review_split"),
    ],
)
def test_review_refusal_cannot_move_stock(
    client: TestClient,
    session_factory: sessionmaker[Session],
    late_swap: tuple[dict[str, object], UUID, UUID],
    change: dict[str, object],
    code: str,
) -> None:
    body, old, new = late_swap
    save_swap(client, body)
    [review] = reviews(client)
    response = client.post(
        f"{URL}/slot-reviews/{review['review_id']}/answer",
        json={**answer_body(review, "move"), **change},
        headers=key(),
    )
    assert response.status_code == 409, response.text
    assert response.json()["context"]["issues"][0]["code"] == code
    assert balances(session_factory, old, new) == (Decimal(76), Decimal(100))
    assert reviews(client) == [review]


def test_slot_basis_refuses_a_second_device_after_contents_changed(
    client: TestClient, late_swap: tuple[dict[str, object], UUID, UUID]
) -> None:
    body, _, _ = late_swap
    basis = client.get(f"{URL}/slots").json()["basis"]
    save_swap(client, {**body, "basis": basis})
    refused = client.put(
        f"{URL}/slots",
        json={**body, "content": "empty", "spool_id": None, "basis": basis},
        headers=key(),
    )
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "slot_changed"
    assert len(reviews(client)) == 1


def test_occupied_spool_moves_to_holder_and_unknown_time_survives_reload(
    client: TestClient, late_swap: tuple[dict[str, object], UUID, UUID]
) -> None:
    body, old, _ = late_swap
    before = client.get(f"{URL}/slots").json()
    request = {
        **body,
        "slot_kind": "external",
        "channel": None,
        "spool_id": str(old),
        "since": None,
        "since_unknown": True,
        "basis": before["basis"],
    }
    refused = client.put(f"{URL}/slots", json=request, headers=key())
    assert refused.status_code == 409, refused.text
    assert refused.json()["code"] == "spool_in_other_slot"

    saved = save_swap(client, {**request, "move": True})
    slots = client.get(f"{URL}/slots").json()
    assert slots["holder"]["spool"]["id"] == str(old)
    assert slots["holder"]["since_unknown"] is True
    assert slots["slots"][0]["content"] == "empty"

    result = client.post(f"{URL}/undo/{saved['event_id']}", json={}, headers=key())
    assert result.status_code == 200, result.text
    assert client.get(f"{URL}/slots").json()["slots"][0]["spool"]["id"] == str(old)


def test_clear_at_unknown_time_survives_reload_and_undo(
    client: TestClient,
    late_swap: tuple[dict[str, object], UUID, UUID],
) -> None:
    body, old, _ = late_swap
    saved = save_swap(
        client,
        {**body, "content": "unknown", "spool_id": None, "since": None, "since_unknown": True},
    )
    now = client.get(f"{URL}/slots").json()["slots"][0]
    assert now["content"] == "unknown" and now["since_unknown"]
    assert client.post(f"{URL}/undo/{saved['event_id']}", json={}, headers=key()).is_success
    restored = client.get(f"{URL}/slots").json()["slots"][0]
    assert restored["spool"]["id"] == str(old) and not restored["since_unknown"]


def test_same_content_can_correct_its_time(
    client: TestClient,
    session_factory: sessionmaker[Session],
    late_swap: tuple[dict[str, object], UUID, UUID],
) -> None:
    body, old, new = late_swap
    request = {**body, "spool_id": str(old), "since": at("08:03").isoformat()}

    assert save_swap(client, request)["changed"] is True
    assert save_swap(client, request)["changed"] is False
    assert balances(session_factory, old, new) == (Decimal(76), Decimal(100))


def test_a_print_spanning_the_swap_reopens_without_a_guessed_split(
    client: TestClient,
    session_factory: sessionmaker[Session],
    late_swap: tuple[dict[str, object], UUID, UUID],
) -> None:
    body, old, new = late_swap
    saved = save_swap(client, {**body, "since": at("18:20").isoformat()})

    reopened = saved["reopened_prints"]
    assert isinstance(reopened, list)
    [attempt_id] = reopened
    assert isinstance(attempt_id, str)
    print_id = UUID(attempt_id)
    assert saved["confirmed_prints"] == []
    assert reviews(client) == []
    with session_factory() as session:
        usage = spools.attempt_usage(session, print_id)
        assert {line.grams for line in usage.lines if line.spool_id == old} == {Decimal(24)}
        assert all(line.grams is None for line in usage.lines if line.spool_id == new)
        assert new in {one.spool_id for one in spools.spools_of_print(session, print_id)}
    assert balances(session_factory, old, new)[0] == Decimal(76)


def test_a_corrected_settlement_is_left_on_its_spool(
    client: TestClient,
    session_factory: sessionmaker[Session],
    late_swap: tuple[dict[str, object], UUID, UUID],
) -> None:
    body, old, new = late_swap
    save_swap(client, body)
    [review] = reviews(client)

    # A second device corrects the print before the owner answers the review.
    with session_factory.begin() as session:
        attempt = session.get_one(Attempt, UUID(str(review["attempt_id"])))
        assert attempt.printer_id is not None
        printer = session.get_one(Printer, attempt.printer_id)
        scene = Scene(session, printer, {"Black B": new})
        scene.confirm(attempt, {"Black B": "18"}, corrects=attempt.settlement_number)

    response = client.post(
        f"{URL}/slot-reviews/{review['review_id']}/answer",
        json=answer_body(review, "move"),
        headers=key(),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "slot_review_stale"
    [stale] = reviews(client)
    assert stale["review_id"] == review["review_id"]
    assert stale["grams"] is None
    assert stale["provenance"] is None
    assert balances(session_factory, old, new) == (Decimal(100), Decimal(82))


def test_latest_review_replaces_its_duplicate_and_undo_recovers_the_earlier_one(
    client: TestClient,
    session_factory: sessionmaker[Session],
    late_swap: tuple[dict[str, object], UUID, UUID],
) -> None:
    body, old, new = late_swap
    save_swap(client, body)
    [first] = reviews(client)
    later_start = save_swap(client, {**body, "since": at("19:00").isoformat()})
    repeated = save_swap(client, body)
    [current] = reviews(client)
    assert current["review_id"] != first["review_id"]

    older_url = f"{URL}/slot-reviews/{first['review_id']}/answer"
    superseded = client.post(older_url, json=answer_body(first, "keep"), headers=key())
    assert superseded.status_code == 409, superseded.text
    assert superseded.json()["code"] == "slot_review_closed"

    current_url = f"{URL}/slot-reviews/{current['review_id']}/answer"
    kept = client.post(current_url, json=answer_body(current, "keep"), headers=key())
    assert kept.status_code == 200, kept.text
    assert reviews(client) == []
    assert balances(session_factory, old, new) == (Decimal(76), Decimal(100))

    for saved in (repeated, later_start):
        undone = client.post(f"{URL}/undo/{saved['event_id']}", json={}, headers=key())
        assert undone.status_code == 200, undone.text

    with session_factory() as session:
        usage = spools.attempt_usage(session, UUID(str(first["attempt_id"])))
        version = usage.settlement_number

    old_version = first["settlement_number"]
    assert isinstance(old_version, int)
    assert version > old_version
    assert reviews(client) == [{**first, "settlement_number": version}]

    stale = client.post(older_url, json=answer_body(first, "move"), headers=key())
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == "slot_review_changed"


def test_moving_unknown_usage_transfers_the_hold_without_booking_grams(
    client: TestClient,
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory.begin() as session:
        scene = empty_scene(session)
        old = scene.add("Black A", 100)
        new = scene.add("Black B", 100)
        scene.load(1, "Black A")
        attempt = scene.end(scene.start_print("Open usage", 1))
        scene.confirm(attempt, {"Black A": None})
        attempt_id = attempt.id
        printer_id = scene.slots_id

    save_swap(
        client,
        {
            "printer_id": str(printer_id),
            "slot_kind": "feeder",
            "channel": 1,
            "content": "spool",
            "spool_id": str(new),
            "since": at("18:00").isoformat(),
        },
    )
    [review] = reviews(client)
    assert review["grams"] is None
    assert review["provenance"] == "manual"
    before = balances(session_factory, old, new)
    moved = client.post(
        f"{URL}/slot-reviews/{review['review_id']}/answer",
        json=answer_body(review, "move"),
        headers=key(),
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["moved"] == [str(attempt_id)]
    with session_factory() as session:
        [usage] = spools.attempt_usage(session, attempt_id).lines
        assert (usage.spool_id, usage.grams) == (new, None)
        stock = spools.free_filament(session, [old, new])
        assert not stock[old].is_upper_bound
        assert stock[new].is_upper_bound
        assert stock[old].new_plates_g == Decimal(100)

    [event] = moved.json()["event_ids"]
    undone = client.post(f"{URL}/undo/{event}", json={}, headers=key())
    assert undone.status_code == 200, undone.text
    assert balances(session_factory, old, new) == before


def test_keep_leaves_stock_alone_and_can_be_undone_from_activity(
    client: TestClient,
    session_factory: sessionmaker[Session],
    late_swap: tuple[dict[str, object], UUID, UUID],
) -> None:
    assert isinstance(client.app, FastAPI)
    registry = client.app.state.undo_registry
    assert isinstance(registry, UndoRegistry)
    assert registry.handler_for(KEPT) is not None

    body, old, new = late_swap
    save_swap(client, body)
    [review] = reviews(client)
    path = f"{URL}/slot-reviews/{review['review_id']}/answer"
    kept = client.post(path, json=answer_body(review, "keep"), headers=key())

    assert kept.status_code == 200, kept.text
    assert reviews(client) == []
    assert balances(session_factory, old, new) == (Decimal(76), Decimal(100))

    closed = client.post(path, json=answer_body(review, "move"), headers=key())
    assert closed.status_code == 409, closed.text
    assert closed.json()["code"] == "slot_review_closed"

    event_id = kept.json()["undo"]["id"]
    undone = client.post(f"/api/v1/activity/{event_id}/undo", headers=key())
    assert undone.status_code == 200, undone.text
    assert reviews(client) == [review]


@pytest.mark.parametrize("with_basis", [False, True])
def test_old_slot_request_fingerprint_is_preserved(
    late_swap: tuple[dict[str, object], UUID, UUID], with_basis: bool
) -> None:
    body, _, _ = late_swap
    old = SlotChangeRequest.model_validate(body).model_dump(mode="json")
    assert set(old) == {
        "printer_id",
        "slot_kind",
        "channel",
        "content",
        "spool_id",
        "since",
        "since_unknown",
        "move",
    }

    newer = SlotChangeRequest.model_validate({**body, **({"basis": "new"} if with_basis else {})})
    assert (fingerprint(newer) == fingerprint(old)) is not with_basis
