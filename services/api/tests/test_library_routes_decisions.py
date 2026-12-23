"""The library routes for tags, archiving and the preferred revision, over HTTP."""

from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from filamentry.library.contracts import SuggestionOrigin, TagSuggestion
from tests.test_library_api import BASE, create, post

pytestmark = pytest.mark.postgres

UNKNOWN = "00000000-0000-0000-0000-000000000000"


def _model(client: TestClient, model_id: str) -> dict[str, Any]:
    model: dict[str, Any] = client.get(f"{BASE}/models/{model_id}").json()

    return model


def _tags(client: TestClient, model_id: str) -> dict[str, str]:
    return {tag["tag"]: tag["state"] for tag in _model(client, model_id)["tags"]}


def _suggest(factory: sessionmaker[Session], model_id: str, tag: str) -> UUID:
    suggestion = TagSuggestion(SuggestionOrigin.AI, UUID(model_id), tag, {}, uuid4())

    with unit_of_work(factory) as session:
        library.suggest_tag(session, suggestion)

    return suggestion.proposal_id


def test_a_tag_is_added_locked_and_removed(client: TestClient) -> None:
    model_id = create(client, "Clip")
    path = f"{BASE}/models/{model_id}/tags"

    for _ in range(2):
        assert client.post(path, json={"tag": "Bracket"}).status_code == 200

    assert _tags(client, model_id) == {"Bracket": "manual"}

    client.put(f"{path}/lock", json={"tag": "bracket", "locked": True})
    assert _tags(client, model_id) == {"Bracket": "locked"}

    client.put(f"{path}/lock", json={"tag": "bracket", "locked": False})
    assert _tags(client, model_id) == {"Bracket": "manual"}

    for _ in range(2):
        assert client.post(f"{path}/remove", json={"tag": "BRACKET"}).status_code == 200

    assert _tags(client, model_id) == {}


def test_a_tag_that_is_not_there_cannot_be_locked(client: TestClient) -> None:
    model_id = create(client, "Clip")
    lock = {"tag": "bracket", "locked": True}

    assert client.put(f"{BASE}/models/{model_id}/tags/lock", json=lock).status_code == 404
    assert client.put(f"{BASE}/models/{UNKNOWN}/tags/lock", json=lock).status_code == 404


@pytest.mark.parametrize(("accept", "tags"), [(True, {"bracket": "accepted"}), (False, {})])
def test_a_tag_suggestion_is_decided_once(
    client: TestClient,
    session_factory: sessionmaker[Session],
    accept: bool,
    tags: dict[str, str],
) -> None:
    model_id = create(client, "Clip")
    proposal_id = _suggest(session_factory, model_id, "bracket")
    path = f"{BASE}/tag-proposals/{proposal_id}/decision"

    answers = [client.post(path, json={"accept": accept}).status_code for _ in range(2)]

    assert answers == [200, 200]
    assert _tags(client, model_id) == tags


def test_rejecting_keeps_the_tag_the_owner_typed_himself(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    model_id = create(client, "Clip")
    proposal_id = _suggest(session_factory, model_id, "bracket")
    client.post(f"{BASE}/models/{model_id}/tags", json={"tag": "bracket"})

    answer = client.post(f"{BASE}/tag-proposals/{proposal_id}/decision", json={"accept": False})

    assert answer.status_code == 200
    assert _tags(client, model_id) == {"bracket": "manual"}


def test_an_unknown_tag_suggestion_is_not_found(client: TestClient) -> None:
    answer = client.post(f"{BASE}/tag-proposals/{UNKNOWN}/decision", json={"accept": True})

    assert answer.status_code == 404


def test_an_archived_model_is_out_of_the_list_until_it_is_restored(client: TestClient) -> None:
    model_id = create(client, "Clip")
    path = f"{BASE}/models/{model_id}/archived"

    def listed() -> int:
        total: int = client.get(f"{BASE}/models").json()["total"]

        return total

    client.put(path, json={"archived": True})
    assert listed() == 0
    assert client.get(f"{BASE}/models/{model_id}").status_code == 200

    client.put(path, json={"archived": False})
    assert listed() == 1


def test_the_preferred_revision_is_in_use_until_the_owner_lets_go(client: TestClient) -> None:
    created = post(client, "/models", {"name": "Clip"}).json()
    parts = f"/parts/{created['part_id']}/revisions"
    old, new = (post(client, parts, {"label": label}).json()["id"] for label in ("a", "b"))

    def preferred() -> dict[str, bool]:
        (part,) = _model(client, created["model_id"])["parts"]

        return {item["id"]: item["is_preferred"] for item in part["revisions"]}

    client.put(f"{BASE}/revisions/{new}/preferred", json={"preferred": True})
    client.put(f"{BASE}/revisions/{old}/preferred", json={"preferred": True})
    assert preferred() == {old: True, new: False}

    client.put(f"{BASE}/revisions/{old}/preferred", json={"preferred": False})
    assert preferred() == {old: False, new: False}

    unknown = client.put(f"{BASE}/revisions/{UNKNOWN}/preferred", json={"preferred": True})
    assert unknown.status_code == 404
