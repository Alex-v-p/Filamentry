"""What the library tells the history about its own entries (``library/undoing.register``)."""

from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from filamentry.activity.contracts import OWNER
from filamentry.catalogue import undoing as catalogue_undoing
from filamentry.core.database import unit_of_work
from filamentry.core.undo import UndoRegistry
from filamentry.library import service as library
from filamentry.library import undoing as library_undoing
from filamentry.library.contracts import SuggestionOrigin, TagSuggestion
from tests.test_activity_history_support import ACTIVITY, Factory, ask, registered
from tests.test_library_api import create, post

pytestmark = pytest.mark.postgres


@pytest.fixture(autouse=True)
def registry(client: TestClient) -> Iterator[None]:
    found = UndoRegistry()
    catalogue_undoing.register(found)
    library_undoing.register(found)

    with registered(client, found):
        yield


def _suggest(factory: Factory, model_id: str, tag: str) -> UUID:
    suggestion = TagSuggestion(SuggestionOrigin.RULE, UUID(model_id), tag, {}, uuid4())

    with unit_of_work(factory) as session:
        library.suggest_tag(session, suggestion)

    return suggestion.proposal_id


def _decide(factory: Factory, proposal_id: UUID, *, accept: bool) -> UUID:
    with unit_of_work(factory) as session:
        event_id = library.decide_tag(
            session, OWNER, proposal_id, accept=accept, logged_by_ai_module=False
        )

    assert event_id is not None

    return event_id


@pytest.mark.parametrize(("accept", "answered"), [(True, "succeeded"), (False, "rejected")])
def test_a_suggested_tag_waits_until_it_is_decided_and_again_after_an_undo(
    client: TestClient, session_factory: Factory, accept: bool, answered: str
) -> None:
    proposal_id = _suggest(session_factory, create(client, "Clip"), "bracket")

    def now() -> tuple[str, bool]:
        [suggested] = ask(client, action="tag.suggested")["items"]

        return suggested["result"], suggested["is_waiting"]

    assert now() == ("proposed", True)

    decided = _decide(session_factory, proposal_id, accept=accept)
    assert now() == (answered, False)

    assert client.post(f"{ACTIVITY}/{decided}/undo").status_code == 200
    assert now() == ("proposed", True)


def test_a_suggestion_that_the_owner_was_ahead_of_asks_nothing(
    client: TestClient, session_factory: Factory
) -> None:
    model_id = create(client, "Clip")
    _suggest(session_factory, model_id, "bracket")

    with unit_of_work(session_factory) as session:
        library.add_tag(session, OWNER, UUID(model_id), "bracket")

    [suggested] = ask(client, action="tag.suggested")["items"]

    assert (suggested["result"], suggested["is_waiting"]) == ("seen", False)


def test_the_entries_of_a_deleted_model_keep_its_name_without_a_link(
    client: TestClient, session_factory: Factory
) -> None:
    model_id = create(client, "Clip")
    _suggest(session_factory, model_id, "bracket")
    client.put(f"/api/v1/library/models/{model_id}/favourite", json={"favourite": True})
    [favourited] = ask(client, action="model.favourited")["items"]
    assert favourited["undo"]["availability"] == "possible"

    with unit_of_work(session_factory) as session:
        library.bulk_archive(session, OWNER, [UUID(model_id)], True)
        library.delete_model(session, OWNER, UUID(model_id))

    entries = ask(client, item_id=model_id)["items"]
    assert len(entries) >= 4

    for entry in entries:
        assert "link" not in {part["type"] for part in entry["sentence"]}
        assert "Clip" in entry["summary"]
        assert entry["undo"]["reason"] == "not_offered"

    [suggested] = [entry for entry in entries if entry["action"] == "tag.suggested"]
    assert (suggested["result"], suggested["is_waiting"]) == ("seen", False)


def test_the_parts_and_revisions_of_a_deleted_model_did_not_go_with_the_demo(
    client: TestClient, session_factory: Factory
) -> None:
    """They have no entry of their own about being deleted, only their model has."""
    created = post(client, "/models", {"name": "Clip"}).json()
    model_id, part_id = created["model_id"], created["part_id"]
    revision = post(client, f"/parts/{part_id}/revisions", {"label": "a"}).json()["id"]
    changed = client.patch(
        f"/api/v1/library/parts/{part_id}",
        json={
            "version": client.get(f"/api/v1/library/models/{model_id}").json()["parts"][0][
                "version"
            ],
            "quantity": 2,
        },
    )
    fitted = post(client, f"/revisions/{revision}/fit", {"verdict": "failed"})
    assert (changed.status_code, fitted.status_code) == (200, 201)

    actions = ("part.updated", "revision.added", "revision.fit_recorded")

    def undo_of(action: str) -> tuple[str, str | None]:
        [found] = ask(client, action=action)["items"]
        assert found["target_id"] in (part_id, revision)

        return found["undo"]["availability"], found["undo"]["reason"]

    assert undo_of("part.updated") == ("possible", None)

    with unit_of_work(session_factory) as session:
        library.bulk_archive(session, OWNER, [UUID(model_id)], True)
        library.delete_model(session, OWNER, UUID(model_id))

    assert {action: undo_of(action) for action in actions} == dict.fromkeys(
        actions, ("impossible", "not_offered")
    )


def test_deleting_a_collection_can_still_be_undone(
    client: TestClient, session_factory: Factory
) -> None:
    with unit_of_work(session_factory) as session:
        collection = library.create_collection(session, OWNER, "Garden")
        library.delete_collection(session, OWNER, collection.id)

    [deleted] = ask(client, action="collection.deleted")["items"]

    assert {item["is_gone"] for item in deleted["items"]} == {True}
    assert deleted["undo"]["availability"] == "possible"
    assert client.post(f"{ACTIVITY}/{deleted['id']}/undo").status_code == 200

    [deleted] = ask(client, action="collection.deleted")["items"]
    assert (deleted["result"], {item["is_gone"] for item in deleted["items"]}) == (
        "undone",
        {False},
    )
