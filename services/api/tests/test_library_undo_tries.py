"""Undo of one action on several models over all its tries (D1, "Selecting")."""

from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from filamentry.activity import service as activity
from filamentry.activity.contracts import OWNER, UndoAvailability
from filamentry.core.errors import ConflictError
from filamentry.library import service as library
from filamentry.library.contracts import NewModel

pytestmark = pytest.mark.postgres


def tags_of(session: Session, model_id: UUID) -> list[str]:
    [model] = library.model_summaries(session, [model_id])

    return sorted(model.tags)


@pytest.fixture
def two_tries(session: Session) -> tuple[list[UUID], list[UUID]]:
    """Three models get "tools" in two tries. The first one had it already."""
    models = [
        library.create_model(session, OWNER, NewModel(name)).model_id
        for name in ("Had it", "First try", "Second try")
    ]
    library.add_tag(session, OWNER, models[0], "tools")
    first = library.bulk_tags(session, OWNER, models[:2], ["tools"], [])
    second = library.bulk_tags(session, OWNER, models[2:], ["tools"], [])
    assert first.event_id is not None and second.event_id is not None

    return models, [first.event_id, second.event_id]


def test_every_try_is_taken_back_and_reads_undone(
    two_tries: tuple[list[UUID], list[UUID]], session: Session
) -> None:
    models, events = two_tries

    undone = library.undo_several(session, OWNER, events)

    assert [tags_of(session, one) for one in models] == [["tools"], [], []]
    assert len(undone) == 2
    assert all(
        activity.get_event(session, one).undo.availability is UndoAvailability.UNDONE
        for one in events
    )

    library.undo_several(session, OWNER, undone)
    assert [tags_of(session, one) for one in models] == [["tools"]] * 3


def test_one_try_that_cannot_be_undone_refuses_all_of_them(
    two_tries: tuple[list[UUID], list[UUID]], session: Session, client: TestClient
) -> None:
    models, events = two_tries
    # The first try is changed afterwards, so it came too late for that one.
    library.remove_tag(session, OWNER, models[1], "tools")
    session.commit()

    answer = client.post("/api/v1/library/undo", json={"event_ids": [str(one) for one in events]})

    assert (answer.status_code, answer.json()["code"]) == (409, "cannot_be_undone")
    session.rollback()
    assert [tags_of(session, one) for one in models] == [["tools"], [], ["tools"]]


def test_the_route_undoes_all_tries(
    two_tries: tuple[list[UUID], list[UUID]], session: Session, client: TestClient
) -> None:
    models, events = two_tries
    session.commit()
    body = {"event_ids": [str(one) for one in events]}
    headers = {"Idempotency-Key": "one-undo"}

    first = client.post("/api/v1/library/undo", json=body, headers=headers)
    again = client.post("/api/v1/library/undo", json=body, headers=headers)

    assert first.status_code == 200
    assert again.json() == first.json()
    session.rollback()
    assert [tags_of(session, one) for one in models] == [["tools"], [], []]


def test_an_entry_that_was_undone_already_refuses_the_request(
    two_tries: tuple[list[UUID], list[UUID]], session: Session
) -> None:
    _, events = two_tries
    library.undo(session, OWNER, events[0])

    with pytest.raises(ConflictError) as refusal:
        library.undo_several(session, OWNER, events)

    assert refusal.value.code == "already_undone"
