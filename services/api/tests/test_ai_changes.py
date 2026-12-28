"""Changes to the library that AI proposed: nothing before the button, and once per proposal."""

from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from filamentry.activity.contracts import OWNER
from filamentry.ai import library_changes
from filamentry.ai.models import LibraryChange
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.idempotency import hold_key
from filamentry.library import service as library
from filamentry.library.contracts import LibraryQuery, ResultLayout
from tests.test_ai_ask_support import API, Demo, Factory, Node, load

pytestmark = pytest.mark.postgres

QUESTION = "Group the cable parts and pause the print"


@pytest.fixture
def node(monkeypatch: pytest.MonkeyPatch, session_factory: Factory) -> Node:
    return Node(monkeypatch)


@pytest.fixture
def demo(
    session_factory: Factory, client: TestClient, monkeypatch: pytest.MonkeyPatch, node: Node
) -> Demo:
    return load(session_factory, client, monkeypatch)


@pytest.fixture
def proposal(demo: Demo, node: Node) -> dict[str, Any]:
    """Create "Cables" with the two models that have the word cable."""
    node.chooses("change_library", change="new_collection", name="Cables", models_text="cable")
    asked = demo.ask(QUESTION)
    assert (asked["outcome"], asked["refused_printer_command"]) == ("change", True)
    # The command isn't sent along.
    assert "pause" not in node.requests[0].data["question"]
    change: dict[str, Any] = asked["change"]

    return change


def _post(
    demo: Demo, change: dict[str, Any], what: str, body: Any = None, key: str | None = None
) -> Any:
    headers = {"Idempotency-Key": key or str(uuid4())}

    return demo.client.post(f"{API}/changes/{change['id']}/{what}", json=body, headers=headers)


def _all_of(change: dict[str, Any], **more: Any) -> dict[str, Any]:
    ids = [item["model_id"] for item in change["items"]]

    return {"name": change["name"], "model_ids": ids, **more}


def _state(demo: Demo, change: dict[str, Any]) -> str:
    state: str = demo.client.get(f"{API}/changes/{change['id']}").json()["state"]

    return state


def _collections(demo: Demo) -> dict[str, int]:
    with unit_of_work(demo.factory) as session:
        return {one.name: one.models for one in library.list_collections(session)}


def _collection_id(demo: Demo, name: str) -> UUID:
    with unit_of_work(demo.factory) as session:
        return next(one.id for one in library.list_collections(session) if one.name == name)


def _change_row(demo: Demo, change: dict[str, Any], alter: Callable[[LibraryChange], None]) -> None:
    with unit_of_work(demo.factory) as session:
        alter(session.get_one(LibraryChange, UUID(change["id"])))


# ── Accepting (criteria 5 and 29) ───────────────────────────────────────────────────────────────
def test_nothing_changes_before_the_button_and_two_presses_make_one(
    demo: Demo, proposal: dict[str, Any]
) -> None:
    names = {item["name"] for item in proposal["items"]}
    assert names == {"Split Ethernet sleeve", "Cable comb, 7 slots"}
    assert "Cables" not in _collections(demo)

    # The answer to the first try got lost: the same request again, and then a second press.
    first = _post(demo, proposal, "accept", _all_of(proposal), key="save-of-cables")
    again = _post(demo, proposal, "accept", _all_of(proposal), key="save-of-cables")
    pressed = _post(demo, proposal, "accept", _all_of(proposal))

    assert [one.json()["state"] for one in (first, again, pressed)] == ["accepted"] * 3
    assert _collections(demo)["Cables"] == 2
    assert first.json()["collection"]["name"] == "Cables"


def test_only_the_ticked_models_and_the_typed_name_count(
    demo: Demo, proposal: dict[str, Any]
) -> None:
    comb = str(demo.model("Cable comb, 7 slots"))
    body = {"name": "Network", "model_ids": [comb]}
    accepted = _post(demo, proposal, "accept", body).json()

    assert [item["model_id"] for item in accepted["items"]] == [comb]
    assert _collections(demo)["Network"] == 1 and "Cables" not in _collections(demo)


def test_a_model_that_was_archived_meanwhile_is_not_saved_silently(
    demo: Demo, proposal: dict[str, Any]
) -> None:
    comb = demo.model("Cable comb, 7 slots")

    with unit_of_work(demo.factory) as session:
        library.set_archived(session, OWNER, comb, True)

    refused = _post(demo, proposal, "accept", _all_of(proposal))
    assert (refused.status_code, refused.json()["code"]) == (409, "change_list_changed")
    assert [one["name"] for one in refused.json()["context"]["gone"]] == ["Cable comb, 7 slots"]
    assert "Cables" not in _collections(demo)

    left = demo.client.get(f"{API}/changes/{proposal['id']}").json()
    assert (left["state"], len(left["items"])) == ("open", 1)
    assert _post(demo, proposal, "accept", _all_of(left)).json()["state"] == "accepted"


def test_a_name_that_is_taken_leaves_the_proposal_open(
    demo: Demo, proposal: dict[str, Any]
) -> None:
    refused = _post(demo, proposal, "accept", _all_of(proposal, name="workshop"))
    assert (refused.status_code, refused.json()["code"]) == (409, "name_taken")
    assert _state(demo, proposal) == "open"

    before = _collections(demo)["Workshop"]
    workshop = str(_collection_id(demo, "Workshop"))
    # The comb is in Workshop already; the sleeve joins it.
    _post(demo, proposal, "accept", _all_of(proposal, collection_id=workshop))
    assert _collections(demo)["Workshop"] == before + 1


def test_a_tag_and_models_out_of_a_collection_are_proposed_and_undone(
    demo: Demo, node: Node
) -> None:
    node.chooses("change_library", change="tag_models", name="tidy", models_text="cable")
    tagged = demo.ask("Tag the cable parts with tidy")["change"]
    assert _post(demo, tagged, "accept", _all_of(tagged)).json()["state"] == "accepted"
    assert _post(demo, tagged, "undo").json()["change"]["state"] == "undone"

    node.chooses(
        "change_library",
        change="collection_models",
        collection="workshop",
        is_taken_out=True,
        models_text="cable comb",
    )
    before = _collections(demo)["Workshop"]
    out = demo.ask("Take the cable comb out of Workshop")["change"]
    assert [item["is_removed"] for item in out["items"]] == [True]
    _post(demo, out, "accept", _all_of(out))
    assert _collections(demo)["Workshop"] == before - 1
    _post(demo, out, "undo")
    assert _collections(demo)["Workshop"] == before


def test_undo_keeps_a_tag_the_owner_removed_and_added_back(demo: Demo, node: Node) -> None:
    node.chooses("change_library", change="tag_models", name="tidy", models_text="cable")
    tagged = demo.ask("Tag the cable parts with tidy")["change"]
    assert _post(demo, tagged, "accept", _all_of(tagged)).json()["state"] == "accepted"

    model_id = demo.model("Cable comb, 7 slots")
    with unit_of_work(demo.factory) as session:
        library.remove_tag(session, OWNER, model_id, "tidy")
        library.add_tag(session, OWNER, model_id, "tidy")

    refused = _post(demo, tagged, "undo")
    assert (refused.status_code, refused.json()["code"]) == (409, "cannot_be_undone")
    assert _state(demo, tagged) == "accepted"
    with demo.factory() as session:
        assert "tidy" in library.model_context(session, model_id).tags


def test_a_change_of_one_named_model_leaves_the_related_ones_out(demo: Demo, node: Node) -> None:
    # The sleeve has the word cable too, so it is shown as related.
    node.chooses("change_library", change="tag_models", name="tidy", models_text="cable comb")
    change = demo.ask("Tag the cable comb with tidy")["change"]

    assert [item["name"] for item in change["items"]] == ["Cable comb, 7 slots"]


def test_models_with_only_some_of_the_words_are_not_proposed(demo: Demo, node: Node) -> None:
    with unit_of_work(demo.factory) as session:
        found = library.ranked_models(session, LibraryQuery(text="cable zebra"))
        assert found.search is not None and found.search.layout is ResultLayout.SOME_WORDS

    node.chooses("change_library", change="tag_models", name="tidy", models_text="cable zebra")

    assert demo.ask("Tag the cable zebra with tidy")["change"] is None


# ── How it ends (criteria 26 and 31) ────────────────────────────────────────────────────────────
def test_it_ends_when_the_last_open_panel_closes(demo: Demo, proposal: dict[str, Any]) -> None:
    here, there = {"panel_id": str(uuid4())}, {"panel_id": str(uuid4())}
    _post(demo, proposal, "panels/open", here)
    _post(demo, proposal, "panels/open", there)

    assert _post(demo, proposal, "panels/close", here).json()["state"] == "open"
    assert _post(demo, proposal, "panels/close", there).json()["state"] == "ended"

    late = _post(demo, proposal, "accept", _all_of(proposal))
    assert (late.status_code, late.json()["code"]) == (409, "change_ended")
    assert "Cables" not in _collections(demo)


def test_turned_down_on_one_device_is_known_on_the_other(
    demo: Demo, proposal: dict[str, Any]
) -> None:
    assert _post(demo, proposal, "turn-down").json()["state"] == "turned_down"
    # Closing the panel afterwards changes nothing about that.
    closed = _post(demo, proposal, "panels/close", {"panel_id": str(uuid4())})
    late = _post(demo, proposal, "accept", _all_of(proposal))

    assert closed.json()["state"] == "turned_down"
    assert (late.status_code, late.json()["code"]) == (409, "change_turned_down")


def test_after_24_hours_it_has_ended_also_before_the_clean_up(
    demo: Demo, proposal: dict[str, Any]
) -> None:
    def make_old(change: LibraryChange) -> None:
        change.ends_at = utc_now() - timedelta(seconds=1)

    _change_row(demo, proposal, make_old)

    assert _state(demo, proposal) == "ended"
    assert _post(demo, proposal, "accept", _all_of(proposal)).json()["code"] == "change_ended"

    library_changes.end_old_changes(demo.factory)

    with unit_of_work(demo.factory) as session:
        row = session.get_one(LibraryChange, UUID(proposal["id"]))
        assert (row.state, row.decided_at) == ("ended", row.ends_at)


def test_nothing_ends_it_while_its_save_is_worked_on(demo: Demo, proposal: dict[str, Any]) -> None:
    """The save has the key and marked the proposal; "Ended" and "Turned down" come in between."""
    key = "save-that-takes-long"
    panel = {"panel_id": str(uuid4())}
    _post(demo, proposal, "panels/open", panel)

    with unit_of_work(demo.factory) as saving:
        hold_key(saving, key)
        library_changes._mark_as_saving(UUID(proposal["id"]), key)

        ended = _post(demo, proposal, "panels/close", panel)
        turned_down = _post(demo, proposal, "turn-down")
        assert _state(demo, proposal) == "saving"
        assert {ended.json()["code"], turned_down.json()["code"]} == {"change_being_saved"}

    # That save broke off with a 503: the proposal is open again, also for the same key.
    assert _state(demo, proposal) == "open"
    assert _post(demo, proposal, "accept", _all_of(proposal), key=key).json()["state"] == "accepted"
    assert _collections(demo)["Cables"] == 2


def test_a_save_that_broke_off_is_undecided(
    demo: Demo, proposal: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def breaks(*args: Any, **options: Any) -> None:
        raise RuntimeError

    with monkeypatch.context() as broken:
        broken.setattr(library, "bulk_collections", breaks)
        failed = _post(demo, proposal, "accept", _all_of(proposal), key="save-that-broke")

    assert failed.status_code == 500
    assert _state(demo, proposal) == "open" and "Cables" not in _collections(demo)

    # The same list with the same key.
    _post(demo, proposal, "accept", _all_of(proposal), key="save-that-broke")
    assert _collections(demo)["Cables"] == 2


# ── Undo (criteria 5 and 17) ────────────────────────────────────────────────────────────────────
def test_undo_removes_the_collection_and_keeps_the_models(
    demo: Demo, proposal: dict[str, Any]
) -> None:
    _post(demo, proposal, "accept", _all_of(proposal))
    undone = _post(demo, proposal, "undo").json()

    assert (undone["change"]["state"], undone["kept"]) == ("undone", [])
    assert "Cables" not in _collections(demo)
    assert demo.model("Cable comb, 7 slots")
    # Twice is once.
    assert _post(demo, proposal, "undo").json()["change"]["state"] == "undone"


def test_undo_keeps_a_collection_that_got_another_model(
    demo: Demo, proposal: dict[str, Any]
) -> None:
    _post(demo, proposal, "accept", _all_of(proposal))
    adapter = demo.model("Spool hub adapter")

    with unit_of_work(demo.factory) as session:
        cables = next(one for one in library.list_collections(session) if one.name == "Cables")
        library.bulk_collections(session, OWNER, [adapter], add=[cables.id], remove=[])

    undone = _post(demo, proposal, "undo").json()

    assert [one["name"] for one in undone["kept"]] == ["Cables"]
    assert _collections(demo)["Cables"] == 1


def test_nothing_left_to_undo_is_said(demo: Demo, proposal: dict[str, Any]) -> None:
    _post(demo, proposal, "accept", _all_of(proposal))

    with unit_of_work(demo.factory) as session:
        cables = next(one for one in library.list_collections(session) if one.name == "Cables")
        library.delete_collection(session, OWNER, cables.id)

    refused = _post(demo, proposal, "undo")

    assert (refused.status_code, refused.json()["code"]) == (409, "cannot_be_undone")
    assert _state(demo, proposal) == "accepted"


def test_it_is_undone_from_activity_as_one_step(demo: Demo, proposal: dict[str, Any]) -> None:
    _post(demo, proposal, "accept", _all_of(proposal))
    with demo.factory() as session:
        outcome = session.get_one(LibraryChange, UUID(proposal["id"])).outcome
        assert outcome is not None
        address = f"/api/v1/activity/{outcome['event_id']}/undo"

    assert demo.client.get(address).status_code == 200
    assert _collections(demo)["Cables"] == 2 and _state(demo, proposal) == "accepted"

    assert demo.client.post(address).status_code == 200
    assert "Cables" not in _collections(demo) and _state(demo, proposal) == "undone"
