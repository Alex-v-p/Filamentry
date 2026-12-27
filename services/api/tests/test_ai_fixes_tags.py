"""A waiting tag suggestion never gets stuck, whatever the owner did with that tag himself."""

from collections.abc import Callable
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import service, suggestions
from filamentry.ai.contracts import Feature
from filamentry.ai.providers import fake
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Lane
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from tests.test_ai_fakes import run_jobs, use_fake_ai

pytestmark = pytest.mark.postgres

TAG = "cable management"  # what the sample AI suggests for a model named after a cable


@pytest.fixture
def model_id(session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> UUID:
    """A model in the real library, with one tag suggestion waiting."""
    use_fake_ai(monkeypatch)

    with unit_of_work(session_factory) as session:
        created = library.create_model(session, OWNER, NewModel("Cable clip")).model_id
        suggestions.request_suggestions(session, created, Feature.TAGS)

    run_jobs(session_factory, Lane.BACKGROUND)

    return created


def _list(client: TestClient, **filters: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = client.get("/api/v1/ai/proposals", params=filters).json()["items"]

    return items


def _decide(client: TestClient, proposal_id: str, verb: str, **body: str) -> Any:
    return client.post(
        f"/api/v1/ai/proposals/{proposal_id}/{verb}",
        json=body,
        headers={"Idempotency-Key": str(uuid4())},
    )


def _tags(client: TestClient, model_id: UUID) -> dict[str, str]:
    model = client.get(f"/api/v1/library/models/{model_id}").json()

    return {tag["tag"]: tag["state"] for tag in model["tags"]}


def _type_tag(client: TestClient, model_id: UUID, tag: str) -> None:
    answer = client.post(f"/api/v1/library/models/{model_id}/tags", json={"tag": tag})

    assert answer.status_code == 200


@pytest.mark.parametrize("verb", ["accept", "reject"])
def test_a_suggestion_for_a_tag_the_owner_typed_can_still_be_answered(
    client: TestClient, model_id: UUID, verb: str
) -> None:
    (waiting,) = _list(client, status="pending")
    _type_tag(client, model_id, "Cable Management")

    first = _decide(client, waiting["id"], verb)
    again = _decide(client, waiting["id"], verb)

    assert (first.status_code, again.status_code) == (200, 200)
    assert again.json()["status"] == first.json()["status"] != "pending"
    assert _tags(client, model_id) == {"Cable Management": "manual"}
    assert _list(client, status="pending") == []


@pytest.mark.parametrize("accept", [True, False])
def test_several_answers_at_once_do_not_get_stuck_either(
    client: TestClient, model_id: UUID, accept: bool
) -> None:
    (waiting,) = _list(client, status="pending")
    _type_tag(client, model_id, TAG)

    answer = client.post(
        "/api/v1/ai/proposals/decisions",
        json={"decisions": [{"proposal_id": waiting["id"], "accept": accept}]},
        headers={"Idempotency-Key": str(uuid4())},
    ).json()

    assert answer["results"][0]["error_code"] is None
    assert _tags(client, model_id) == {TAG: "manual"}


def _typed(client: TestClient, model_id: UUID, suggested: dict[str, Any]) -> None:
    _type_tag(client, model_id, TAG)


def _removed(client: TestClient, model_id: UUID, suggested: dict[str, Any]) -> None:
    client.post(f"/api/v1/library/models/{model_id}/tags/remove", json={"tag": TAG})


def _accepted_in_the_library(client: TestClient, model_id: UUID, suggested: dict[str, Any]) -> None:
    (tag,) = client.get(f"/api/v1/library/models/{model_id}").json()["tags"]
    client.post(
        f"/api/v1/library/tag-proposals/{tag['proposal_id']}/decision", json={"accept": True}
    )


@pytest.mark.parametrize(
    ("decide_elsewhere", "status", "answer_to_reject"),
    [
        (_typed, "superseded", 200),
        (_removed, "rejected", 200),
        # As after accepting it here: no longer waiting, but it can be undone.
        (_accepted_in_the_library, "accepted", 409),
    ],
)
def test_a_suggestion_closes_when_the_owner_decides_that_tag(
    client: TestClient,
    model_id: UUID,
    decide_elsewhere: Callable[[TestClient, UUID, dict[str, Any]], None],
    status: str,
    answer_to_reject: int,
) -> None:
    (waiting,) = _list(client, status="pending")
    decide_elsewhere(client, model_id, waiting)
    tags = _tags(client, model_id)

    assert _list(client, status="pending") == []
    assert [item["status"] for item in _list(client)] == [status]

    # An answer from a screen that still showed it changes no tag.
    assert _decide(client, waiting["id"], "reject").status_code == answer_to_reject
    assert _tags(client, model_id) == tags


def test_rejecting_right_after_accepting_in_the_library_keeps_that_tag(
    client: TestClient, model_id: UUID
) -> None:
    (waiting,) = _list(client, status="pending")
    _accepted_in_the_library(client, model_id, waiting)

    assert _decide(client, waiting["id"], "reject").status_code == 200
    assert _tags(client, model_id) == {TAG: "accepted"}


def test_other_tags_leave_the_suggestion_waiting(client: TestClient, model_id: UUID) -> None:
    _type_tag(client, model_id, "bracket")

    assert len(_list(client, status="pending")) == 1


def test_a_tag_the_owner_removed_is_not_brought_back_by_an_old_accept(
    client: TestClient, model_id: UUID
) -> None:
    (waiting,) = _list(client, status="pending")
    _removed(client, model_id, waiting)

    refused = _decide(client, waiting["id"], "accept")

    assert refused.status_code == 409
    assert TAG not in _tags(client, model_id)


def test_an_edited_suggestion_is_accepted_beside_the_tag_the_owner_typed(
    client: TestClient, model_id: UUID
) -> None:
    (waiting,) = _list(client, status="pending")
    _type_tag(client, model_id, TAG)

    accepted = _decide(client, waiting["id"], "accept", value="cable clip")

    assert accepted.json()["status"] == "accepted"
    assert _tags(client, model_id) == {TAG: "manual", "cable clip": "accepted"}


@pytest.mark.parametrize("is_listed_first", [True, False])
def test_a_suggestion_accepted_in_the_library_counts_as_accepted_and_can_be_undone(
    client: TestClient, model_id: UUID, is_listed_first: bool
) -> None:
    (waiting,) = _list(client, status="pending")
    _accepted_in_the_library(client, model_id, waiting)

    if is_listed_first:
        _list(client)

    accepted = _decide(client, waiting["id"], "accept").json()
    undone = _decide(client, waiting["id"], "undo")

    assert (accepted["status"], accepted["accepted_value"]) == ("accepted", {"tag": TAG})
    assert undone.json()["status"] == "undone"
    assert _tags(client, model_id) == {}


def test_undo_leaves_an_accepted_tag_that_he_renamed(
    client: TestClient, session_factory: sessionmaker[Session], model_id: UUID
) -> None:
    (waiting,) = _list(client, status="pending")
    _decide(client, waiting["id"], "accept")

    with unit_of_work(session_factory) as session:
        (tag,) = library.list_tags(session).tags
        library.rename_tag(session, OWNER, tag.id, "cords", version=tag.version)

    assert _decide(client, waiting["id"], "undo").json()["code"] == "not_undoable"
    assert _tags(client, model_id) == {"cords": "accepted"}


def _typed_then_removed(client: TestClient, model_id: UUID, suggested: dict[str, Any]) -> None:
    _typed(client, model_id, suggested)
    _list(client)
    _removed(client, model_id, suggested)


def _accepted_then_removed(client: TestClient, model_id: UUID, suggested: dict[str, Any]) -> None:
    _accepted_in_the_library(client, model_id, suggested)
    _list(client)
    _removed(client, model_id, suggested)


@pytest.mark.parametrize("refuse", [_removed, _typed_then_removed, _accepted_then_removed])
@pytest.mark.parametrize("auto_accept", [False, True])
def test_a_refused_tag_does_not_come_back_in_another_spelling(
    client: TestClient,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    model_id: UUID,
    refuse: Callable[[TestClient, UUID, dict[str, Any]], None],
    auto_accept: bool,
) -> None:
    (waiting,) = _list(client, status="pending")
    refuse(client, model_id, waiting)
    _list(client)

    monkeypatch.setattr(fake, "SAMPLE_TAGS", (("cable", "cablemanagement"),))

    with unit_of_work(session_factory) as session:
        service.controls(session).auto_accept_tags = auto_accept
        suggestions.request_suggestions(session, model_id, Feature.TAGS)

    run_jobs(session_factory, Lane.BACKGROUND)

    assert [item["id"] for item in _list(client)] == [waiting["id"]]
    assert _tags(client, model_id) == {}
