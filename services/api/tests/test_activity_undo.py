"""Undone, corrected, still possible to undo: worked out from newer entries, never written back."""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity import service
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    OWNER,
    ActivityEvent,
    ActivityResult,
    UndoAvailability,
    UndoRule,
)
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError
from filamentry.core.ids import new_id

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]
Record = Callable[..., UUID]

SPOOL = new_id()
WEIGHT = f"spool.anchor:{SPOOL}"
NAME = f"spool.name:{SPOOL}"

WEIGHED = ActivityEvent(
    OWNER,
    "spool.weighed",
    "spool",
    SPOOL,
    "Weighed White: 584 g left.",
    changes={"net_g": {"from": "553", "to": "584"}},
    undo=UndoRule(possible=True, depends_on=(WEIGHT,)),
    ends_undo={WEIGHT: "newer_weighing"},
)
RENAMED = replace(
    WEIGHED,
    action="spool.renamed",
    summary="Renamed White.",
    undo=UndoRule(possible=True, depends_on=(NAME,)),
    ends_undo={NAME: CHANGED_SINCE},
)
UNDID = ActivityEvent(OWNER, "spool.change_undone", "spool", SPOOL, "Undid a change to White.")


@pytest.fixture
def record(session_factory: Factory) -> Record:
    def write(event: ActivityEvent, **changes: Any) -> UUID:
        with unit_of_work(session_factory) as session:
            return service.record(session, replace(event, **changes))

    return write


@pytest.fixture
def undo(record: Record) -> Record:
    return lambda event_id: record(UNDID, undoes_event_id=event_id)


@pytest.fixture
def state(session_factory: Factory) -> Callable[[UUID], tuple[str, str | None, UUID | None]]:
    def read(event_id: UUID) -> tuple[str, str | None, UUID | None]:
        with session_factory() as session:
            found = service.get_event(session, event_id).undo

        return found.availability, found.reason, found.by_event_id

    return read


def test_an_entry_without_a_rule_offers_no_undo(record: Record, state: Any) -> None:
    plain = record(ActivityEvent(OWNER, "auth.signed_in", "account", None, "Signed in."))

    assert state(plain) == (UndoAvailability.IMPOSSIBLE, "not_offered", None)


def test_a_reason_given_when_it_happened_stays(record: Record, state: Any) -> None:
    deleted = record(UNDID, undo=UndoRule(possible=False, reason="pictures_deleted"))

    assert state(deleted) == (UndoAvailability.IMPOSSIBLE, "pictures_deleted", None)


def test_undoing_adds_an_entry_and_changes_none(
    record: Record, undo: Record, state: Any, session_factory: Factory
) -> None:
    def stored() -> Any:
        with session_factory() as session:
            return session.execute(
                text("SELECT to_jsonb(e) FROM activity_events e WHERE id = :id"), {"id": weighed}
            ).scalar_one()

    weighed = record(WEIGHED)
    before = stored()
    undone = undo(weighed)

    assert stored() == before
    assert state(weighed) == (UndoAvailability.UNDONE, None, undone)
    assert state(undone)[0] == UndoAvailability.POSSIBLE


def test_an_undo_can_be_undone_and_the_first_entry_undone_again(
    record: Record, undo: Record, state: Any
) -> None:
    weighed = record(WEIGHED)
    first = undo(weighed)
    put_back = undo(first)

    assert state(weighed)[0] == UndoAvailability.POSSIBLE
    assert state(first) == (UndoAvailability.UNDONE, None, put_back)

    again = undo(weighed)

    assert state(weighed) == (UndoAvailability.UNDONE, None, again)
    assert state(put_back) == (UndoAvailability.UNDONE, None, again)


def test_a_newer_value_stands_in_the_way_until_it_is_undone(
    record: Record, undo: Record, state: Any
) -> None:
    older = record(WEIGHED)
    newer = record(WEIGHED)
    renamed = record(RENAMED)

    assert state(older) == (UndoAvailability.IMPOSSIBLE, "newer_weighing", newer)
    assert state(newer)[0] == UndoAvailability.POSSIBLE
    assert state(renamed)[0] == UndoAvailability.POSSIBLE

    with pytest.raises(ConflictError) as refused:
        undo(older)

    assert refused.value.code == "cannot_be_undone"
    assert refused.value.context == {"reason": "newer_weighing", "by_event_id": str(newer)}

    undo(newer)

    assert state(older)[0] == UndoAvailability.POSSIBLE


def test_an_undo_cannot_be_undone_after_the_value_changed(
    record: Record, undo: Record, state: Any
) -> None:
    undone = undo(record(RENAMED))
    newer = record(RENAMED)

    assert state(undone) == (UndoAvailability.IMPOSSIBLE, CHANGED_SINCE, newer)


def test_an_entry_that_is_no_anchor_can_be_undone_after_a_newer_one(
    record: Record, state: Any
) -> None:
    threw_away = record(WEIGHED, undo=UndoRule(possible=True), ends_undo={})
    record(WEIGHED)

    assert state(threw_away)[0] == UndoAvailability.POSSIBLE


def test_undoing_twice_at_the_same_moment_makes_one_undo(
    record: Record, undo: Record, session_factory: Factory
) -> None:
    weighed = record(WEIGHED)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as first:
            service.require_undoable(first, weighed)
            second = pool.submit(undo, weighed)
            service.record(first, replace(UNDID, undoes_event_id=weighed))

        with pytest.raises(ConflictError) as refused:
            second.result(timeout=10)

    assert refused.value.code == "already_undone"


def test_a_redelivered_undo_is_the_same_undo(record: Record) -> None:
    weighed = record(WEIGHED)
    undoing = replace(UNDID, undoes_event_id=weighed, dedupe_key="undo-once")

    assert record(undoing) == record(undoing)


def test_a_corrected_entry_reads_as_saved_again_after_undoing_the_correction(
    record: Record, undo: Record, client: TestClient
) -> None:
    weighed = record(WEIGHED)
    corrected = record(WEIGHED, action="spool.corrected", corrects_event_id=weighed)

    def results() -> dict[str, str]:
        items = client.get("/api/v1/activity").json()["items"]
        return {item["id"]: item["result"] for item in items}

    def found(result: ActivityResult) -> list[str]:
        answer = client.get("/api/v1/activity", params={"result": result})
        return [item["id"] for item in answer.json()["items"]]

    assert results() == {str(weighed): "corrected", str(corrected): "succeeded"}
    assert found(ActivityResult.CORRECTED) == [str(weighed)]

    undone = undo(corrected)

    assert results() == {
        str(weighed): "succeeded",
        str(corrected): "undone",
        str(undone): "succeeded",
    }
    assert found(ActivityResult.CORRECTED) == []
    assert found(ActivityResult.UNDONE) == [str(corrected)]
    assert found(ActivityResult.SUCCEEDED) == [str(undone), str(weighed)]
