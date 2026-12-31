"""The routes that the page of a model saves with: what a form holds, repeats, refusals and Undo."""

from decimal import Decimal
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity.contracts import OWNER
from filamentry.library import service as library
from filamentry.library.contracts import SuggestionOrigin, TagSuggestion
from tests.test_library_page_support import Sleeve, entry_count

pytestmark = pytest.mark.postgres

BASE = "/api/v1/library"
LINK = "https://example.invalid/sleeve"


@pytest.fixture
def sleeve(session: Session) -> Sleeve:
    """Revisions a and b, with b in use. Neither file says its unit."""
    made = Sleeve(session, "a", "b")
    made.attach("a", "sleeve-a.stl", (25, 27, 18))
    made.attach("b", "sleeve-b.stl", (25, 27, 12))
    session.commit()

    return made


def _page(client: TestClient, sleeve: Sleeve) -> dict[str, Any]:
    found: dict[str, Any] = client.get(f"/api/v1/catalogue/models/{sleeve.id}/page").json()

    return found


def _card(client: TestClient, sleeve: Sleeve, label: str) -> dict[str, Any]:
    found: dict[str, Any] = next(
        one for one in _page(client, sleeve)["revisions"] if one["label"] == label
    )

    return found


def _in_use(client: TestClient, sleeve: Sleeve) -> str:
    [label] = [one["label"] for one in _page(client, sleeve)["revisions"] if one["is_in_use"]]

    return str(label)


def _entries(sleeve: Sleeve) -> int:
    # What another session saved is only seen in a new transaction.
    sleeve.session.rollback()

    return entry_count(sleeve.session)


def _save_twice(
    client: TestClient, sleeve: Sleeve, method: str, path: str, body: dict[str, Any] | None
) -> dict[str, Any]:
    """The same request again, as after a lost answer, gets the same answer and saves nothing."""
    before = _entries(sleeve)
    headers = {"Idempotency-Key": str(uuid4())}
    done = client.request(method, f"{BASE}{path}", json=body, headers=headers)
    again = client.request(method, f"{BASE}{path}", json=body, headers=headers)
    answer: dict[str, Any] = done.json()

    assert done.is_success, done.text
    assert again.json() == answer
    assert _entries(sleeve) == before + 1
    assert answer["event_id"] is not None

    return answer


def _undo(client: TestClient, answer: dict[str, Any]) -> None:
    undone = client.post(f"{BASE}/undo/{answer['event_id']}")

    assert undone.status_code == 200, undone.text


# --- Fit, unit and size -------------------------------------------------------------------------


def test_the_fit_form(client: TestClient, session: Session, sleeve: Sleeve) -> None:
    attempt_id = sleeve.printed("a")
    session.commit()
    path = f"/revisions/{sleeve.revisions['a']}/fit"
    form = {
        "version": sleeve.version("a"),
        "verdict": "fit_confirmed",
        "note": "Sits flat",
        "noted_on": "2026-01-05",
        "attempt_id": str(attempt_id),
        "measured_mm": {"z": "17.9"},
        "use_now": True,
    }

    answer = _save_twice(client, sleeve, "PUT", path, form)

    card = _card(client, sleeve, "a")
    assert (card["status"], card["note"], card["is_in_use"]) == ("fits", "Sits flat", True)
    assert (card["fit"]["noted_on"], card["fit"]["attempt_id"]) == ("2026-01-05", str(attempt_id))
    assert Decimal(card["size"]["measured"]["z"]) == Decimal("17.9")
    assert card["size"]["measured"]["x"] is None

    stale = client.put(f"{BASE}{path}", json=form)
    no_side = client.put(f"{BASE}{path}", json={**form, "measured_mm": {"x": "0"}})
    assert (stale.status_code, no_side.status_code) == (409, 422)

    _undo(client, answer)
    card = _card(client, sleeve, "a")
    assert (card["status"], card["note"], card["is_in_use"]) == ("not_checked", None, False)
    assert card["size"]["measured"] is None


def test_the_unit_form(client: TestClient, sleeve: Sleeve) -> None:
    path = f"/revisions/{sleeve.revisions['b']}/unit"
    form = {
        "version": sleeve.version("b"),
        "choice": "cm",
        "also_revision_ids": [str(sleeve.revisions["a"])],
    }

    answer = _save_twice(client, sleeve, "PUT", path, form)

    heights = [Decimal(_card(client, sleeve, label)["size"]["value"]["z"]) for label in "ab"]
    assert heights == [Decimal(180), Decimal(120)]

    stale = client.put(f"{BASE}{path}", json=form)
    two_answers = client.put(f"{BASE}{path}", json={**form, "measured_mm": {"z": "12"}})
    assert (stale.status_code, two_answers.status_code) == (409, 422)

    _undo(client, answer)
    origins = [_card(client, sleeve, label)["size"]["origin"] for label in "ab"]
    assert origins == ["assumed_mm", "assumed_mm"]


def test_a_unit_set_elsewhere_is_not_overwritten(client: TestClient, sleeve: Sleeve) -> None:
    form = {
        "version": sleeve.version("b"),
        "choice": "cm",
        "also_revision_ids": [str(sleeve.revisions["a"])],
    }
    on_phone = {"version": sleeve.version("a"), "choice": "inch"}
    client.put(
        f"{BASE}/revisions/{sleeve.revisions['a']}/unit",
        json=on_phone,
        headers={"Idempotency-Key": str(uuid4())},
    ).raise_for_status()

    answer = client.put(
        f"{BASE}/revisions/{sleeve.revisions['b']}/unit",
        json=form,
        headers={"Idempotency-Key": str(uuid4())},
    )

    assert (answer.status_code, answer.json()["code"]) == (409, "changed_elsewhere")
    sizes = {label: _card(client, sleeve, label)["size"] for label in "ab"}
    assert Decimal(sizes["a"]["mm_per_unit"]) == Decimal("25.4")
    assert sizes["b"]["origin"] == "assumed_mm"


def test_a_measurement_tells_the_unit(client: TestClient, sleeve: Sleeve) -> None:
    path = f"/revisions/{sleeve.revisions['b']}/unit"
    form = {"version": sleeve.version("b"), "measured_mm": {"x": "635", "y": None, "z": None}}

    _save_twice(client, sleeve, "PUT", path, form)

    size = _card(client, sleeve, "b")["size"]
    assert (size["origin"], Decimal(size["mm_per_unit"])) == ("set_by_you", Decimal("25.4"))


def test_the_size_of_a_model_without_a_revision(client: TestClient, session: Session) -> None:
    guard = Sleeve(session, name="Fan guard")
    session.commit()
    path = f"/models/{guard.id}/size"
    version = _page(client, guard)["model"]["version"]
    form = {"version": version, "measured_mm": {"x": "120", "y": "120", "z": "4"}}

    answer = _save_twice(client, guard, "PUT", path, form)
    assert Decimal(_page(client, guard)["size"]["value"]["z"]) == Decimal(4)

    stale = client.put(f"{BASE}{path}", json=form)
    no_side = client.put(f"{BASE}{path}", json={**form, "measured_mm": {"x": "0"}})
    assert (stale.status_code, no_side.status_code) == (409, 422)

    _undo(client, answer)
    assert _page(client, guard)["size"]["value"] is None


# --- Related models and tags --------------------------------------------------------------------


def test_the_answer_about_a_related_model(
    client: TestClient, session: Session, sleeve: Sleeve
) -> None:
    other = Sleeve(session, "1", name="First try")
    session.commit()
    path = f"/models/{sleeve.id}/related/{other.id}"

    answer = _save_twice(client, sleeve, "PUT", path, {"answer": "linked"})
    assert [one["model_id"] for one in _page(client, other)["model"]["related"]] == [str(sleeve.id)]

    wrong = client.put(f"{BASE}{path}", json={"answer": "perhaps"})
    itself = client.put(f"{BASE}/models/{sleeve.id}/related/{sleeve.id}", json={"answer": "linked"})
    assert (wrong.status_code, itself.status_code) == (422, 422)

    _undo(client, answer)
    assert _page(client, sleeve)["model"]["related"] == []


def test_only_my_own_tags(client: TestClient, sleeve: Sleeve) -> None:
    path = f"/models/{sleeve.id}/own-tags"

    answer = _save_twice(client, sleeve, "PUT", path, {"own_tags_only": True})
    assert _page(client, sleeve)["model"]["own_tags_only"]

    assert client.put(f"{BASE}{path}", json={}).status_code == 422

    _undo(client, answer)
    assert not _page(client, sleeve)["model"]["own_tags_only"]


def test_keeping_a_tag_as_mine(client: TestClient, session: Session, sleeve: Sleeve) -> None:
    proposal_id = uuid4()
    library.suggest_tag(
        session, TagSuggestion(SuggestionOrigin.AI, sleeve.id, "wall", {}, proposal_id)
    )
    library.decide_tag(session, OWNER, proposal_id, accept=True)
    session.commit()
    path = f"/models/{sleeve.id}/tags/keep"

    _save_twice(client, sleeve, "POST", path, {"tag": "wall"})

    [tag] = _page(client, sleeve)["model"]["tags"]
    assert (tag["state"], tag["origin"]) == ("manual", None)
    assert client.post(f"{BASE}{path}", json={"tag": "ceiling"}).status_code == 404


# --- Undo from the message ----------------------------------------------------------------------


def test_undo_of_a_switch_puts_back_no_choice(client: TestClient, sleeve: Sleeve) -> None:
    path = f"/revisions/{sleeve.revisions['a']}/preferred"

    answer = _save_twice(client, sleeve, "PUT", path, {"preferred": True})
    assert _in_use(client, sleeve) == "a"

    _undo(client, answer)
    assert _in_use(client, sleeve) == "b"
    assert not _page(client, sleeve)["owner_chose"]


def test_undo_of_an_added_revision_puts_back_the_earlier_choice(
    client: TestClient, session: Session, sleeve: Sleeve
) -> None:
    library.set_preferred(session, OWNER, sleeve.revisions["a"], True)
    session.commit()
    path = f"/parts/{sleeve.part_id}/revisions"

    answer = _save_twice(client, sleeve, "POST", path, {"label": "c", "use_now": True})
    assert _in_use(client, sleeve) == "c"

    _undo(client, answer)
    page = _page(client, sleeve)
    assert _in_use(client, sleeve) == "a"
    assert page["owner_chose"]
    assert len(page["revisions"]) == 2


@pytest.mark.parametrize(
    ("method", "body", "left"),
    [
        ("PUT", {"url": f"{LINK}/v2", "label": None}, [f"{LINK}/v2"]),
        ("DELETE", None, []),
    ],
)
def test_undo_of_a_changed_link(
    client: TestClient,
    session: Session,
    sleeve: Sleeve,
    method: str,
    body: dict[str, Any] | None,
    left: list[str],
) -> None:
    link_id = library.add_source(session, OWNER, sleeve.id, LINK)
    session.commit()

    def links() -> list[str]:
        return [one["url"] for one in _page(client, sleeve)["model"]["links"]]

    answer = _save_twice(client, sleeve, method, f"/sources/{link_id}", body)
    assert links() == left

    _undo(client, answer)
    assert links() == [LINK]
