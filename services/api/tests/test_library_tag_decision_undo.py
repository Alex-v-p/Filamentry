"""A decision on a suggested tag has an entry, and undoing it brings the suggestion back (D1)."""

from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai import proposals
from filamentry.core.database import unit_of_work
from filamentry.library import service as library
from filamentry.library.contracts import SuggestionOrigin, TagSuggestion
from tests.test_ai_history_support import TAG, clip, proposal_of, suggest
from tests.test_library_api import BASE, create

pytestmark = pytest.mark.postgres
__all__ = ["clip"]

AI = "/api/v1/ai/proposals"


def _suggest(
    factory: sessionmaker[Session],
    model_id: str,
    tag: str,
    origin: SuggestionOrigin = SuggestionOrigin.AI,
) -> UUID:
    suggestion = TagSuggestion(origin, UUID(model_id), tag, {}, uuid4())

    with unit_of_work(factory) as session:
        library.suggest_tag(session, suggestion)

    return suggestion.proposal_id


def _tags(client: TestClient, model_id: str) -> dict[str, str]:
    model = client.get(f"{BASE}/models/{model_id}").json()

    return {tag["tag"]: tag["state"] for tag in model["tags"]}


def _decide(client: TestClient, proposal_id: UUID, *, accept: bool, key: str) -> str | None:
    response = client.post(
        f"{BASE}/tag-proposals/{proposal_id}/decision",
        json={"accept": accept},
        headers={"Idempotency-Key": key},
    )
    assert response.status_code == 200
    event_id: str | None = response.json()["event_id"]

    return event_id


def _undo(client: TestClient, event_id: str | None) -> None:
    assert client.post(f"{BASE}/undo/{event_id}").status_code == 200


@pytest.mark.parametrize("accept", [True, False])
@pytest.mark.parametrize("origin", [SuggestionOrigin.AI, SuggestionOrigin.RULE])
def test_undoing_a_decision_brings_the_suggestion_back(
    client: TestClient,
    session_factory: sessionmaker[Session],
    accept: bool,
    origin: SuggestionOrigin,
) -> None:
    model_id = create(client, "Clip")
    proposal_id = _suggest(session_factory, model_id, "bracket", origin)

    event_id = _decide(client, proposal_id, accept=accept, key="decision-1")
    repeated = _decide(client, proposal_id, accept=accept, key="decision-1")
    _undo(client, event_id)

    assert repeated == event_id
    assert _tags(client, model_id) == {"bracket": "suggested"}

    # It asks again, so it can be decided again.
    assert _decide(client, proposal_id, accept=True, key="decision-2") is not None
    assert _tags(client, model_id) == {"bracket": "accepted"}


def test_accepting_a_tag_that_was_there_has_nothing_to_undo(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    model_id = create(client, "Clip")
    proposal_id = _suggest(session_factory, model_id, "wallmount")
    client.post(f"{BASE}/models/{model_id}/tags", json={"tag": "wall mount"})

    assert _decide(client, proposal_id, accept=True, key="decision-1") is None
    assert _tags(client, model_id) == {"wall mount": "manual"}


def test_a_decision_that_changes_nothing_has_no_entry(
    client: TestClient, session_factory: sessionmaker[Session]
) -> None:
    model_id = create(client, "Clip")
    proposal_id = _suggest(session_factory, model_id, "bracket")
    _decide(client, proposal_id, accept=True, key="decision-1")

    assert _decide(client, proposal_id, accept=True, key="decision-2") is None


@pytest.mark.parametrize("origin", list(SuggestionOrigin))
def test_a_suggested_tag_that_matches_says_where_it_came_from(
    client: TestClient, session_factory: sessionmaker[Session], origin: SuggestionOrigin
) -> None:
    model_id = create(client, "Clip")
    _suggest(session_factory, model_id, "bracket", origin)

    found = client.get(f"{BASE}/near-misses", params={"text": "bracket"}).json()

    assert [match["origin"] for match in found["suggested_tags"]] == [origin.value]


# --- The AI module sees the same suggestion ------------------------------------------------------


def _ai_proposal(client: TestClient, proposal_id: UUID) -> dict[str, str]:
    """As the list shows it, which is also when the AI module looks at the library."""
    items = client.get(AI, params={"kind": "tag"}).json()["items"]

    found: dict[str, str] = next(one for one in items if one["id"] == str(proposal_id))

    return found


def _ai_accept(client: TestClient, proposal_id: UUID) -> str:
    response = client.post(
        f"{AI}/{proposal_id}/accept", json={}, headers={"Idempotency-Key": "ai-accept"}
    )
    assert response.status_code == 200, response.text
    status: str = response.json()["status"]

    return status


@pytest.mark.parametrize("is_listed_again", [True, False])
@pytest.mark.parametrize("accept", [True, False])
def test_an_undone_library_decision_waits_in_the_ai_module_again(
    client: TestClient,
    session_factory: sessionmaker[Session],
    clip: UUID,
    accept: bool,
    is_listed_again: bool,
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)
    event_id = _decide(client, proposal_id, accept=accept, key="decision-1")
    assert _ai_proposal(client, proposal_id)["status"] != "pending"

    _undo(client, event_id)

    if is_listed_again:
        assert _ai_proposal(client, proposal_id)["status"] == "pending"

    assert _ai_accept(client, proposal_id) == "accepted"
    assert _tags(client, str(clip))[TAG] == "accepted"


def test_a_tag_typed_and_then_undone_leaves_the_suggestion_waiting(
    client: TestClient, session_factory: sessionmaker[Session], clip: UUID
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)
    client.post(f"{BASE}/models/{clip}/tags", json={"tag": TAG})
    assert _ai_proposal(client, proposal_id)["status"] == "superseded"
    [typed, *_] = client.get("/api/v1/activity", params={"item_id": str(clip)}).json()["items"]

    _undo(client, typed["id"])

    assert _ai_proposal(client, proposal_id)["status"] == "pending"


def test_a_tag_rejected_in_the_ai_module_stays_rejected(
    client: TestClient, session_factory: sessionmaker[Session], clip: UUID
) -> None:
    suggest(session_factory, clip)
    proposal_id = proposal_of(session_factory, clip)

    with unit_of_work(session_factory) as session:
        proposals.decide(session, OWNER, proposal_id, accept=False)

    assert _ai_proposal(client, proposal_id)["status"] == "rejected"
