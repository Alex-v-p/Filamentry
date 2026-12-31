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
    record: Record, undo: Record, state: Any, session_factory: Factory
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
    with session_factory() as session:
        in_the_way = service.get_event(session, newer)

    # Also what the page needs to say what it is now, and since when.
    assert refused.value.context == {
        "reason": "newer_weighing",
        "by_event_id": str(newer),
        "by_occurred_at": in_the_way.occurred_at.isoformat(),
        "by_measured_at": None,
        "newer_changes": {"net_g": {"from": "553", "to": "584"}},
    }

    undo(newer)

    assert state(older)[0] == UndoAvailability.POSSIBLE


def test_an_undo_cannot_be_undone_after_the_value_changed(
    record: Record, undo: Record, state: Any
) -> None:
    undone = undo(record(RENAMED))
    newer = record(RENAMED)

    assert state(undone) == (UndoAvailability.IMPOSSIBLE, CHANGED_SINCE, newer)


def test_of_two_undone_values_only_the_last_undo_can_be_undone(
    record: Record, undo: Record, state: Any
) -> None:
    older = record(WEIGHED)
    newer = record(WEIGHED)
    undid_newer = undo(newer)
    undid_older = undo(older)

    # Putting the newer value back would skip the older one, which was in force before it.
    assert state(undid_newer) == (UndoAvailability.IMPOSSIBLE, CHANGED_SINCE, undid_older)
    assert state(undid_older)[0] == UndoAvailability.POSSIBLE

    with pytest.raises(ConflictError) as refused:
        undo(undid_newer)

    assert refused.value.code == "cannot_be_undone"


def test_values_are_put_back_in_order_and_undone_in_reverse(
    record: Record, undo: Record, state: Any, session_factory: Factory
) -> None:
    older = record(WEIGHED)
    newer = record(WEIGHED)
    undid_newer = undo(newer)
    put_back_older = undo(undo(older))

    assert state(undid_newer)[0] == UndoAvailability.POSSIBLE
    assert state(put_back_older)[0] == UndoAvailability.POSSIBLE

    put_back_newer = undo(undid_newer)
    in_the_way = (UndoAvailability.IMPOSSIBLE, "newer_weighing", put_back_newer)

    assert state(older) == in_the_way
    assert state(put_back_older) == in_the_way
    assert state(put_back_newer)[0] == UndoAvailability.POSSIBLE

    with session_factory() as session, pytest.raises(ConflictError) as refused:
        service.require_undoable(session, put_back_older)

    assert refused.value.code == "cannot_be_undone"

    undo(put_back_newer)

    assert state(put_back_older)[0] == UndoAvailability.POSSIBLE


def test_an_older_value_put_back_stands_in_the_way_of_a_newer_undo(
    record: Record, undo: Record, state: Any
) -> None:
    undid_older = undo(record(WEIGHED))
    undid_newer = undo(record(WEIGHED))

    # The value is unknown again, as each of these left it: either one can be put back first.
    assert state(undid_older)[0] == UndoAvailability.POSSIBLE
    assert state(undid_newer)[0] == UndoAvailability.POSSIBLE

    put_back = undo(undid_older)

    assert state(undid_newer) == (UndoAvailability.IMPOSSIBLE, "newer_weighing", put_back)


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


# --- What stands in the way of an amount (D9, "Other reasons") ------------------------------------


def test_the_time_of_a_newer_amount_is_when_it_was_measured(
    record: Record, undo: Record, session_factory: Factory
) -> None:
    measured_at = "2026-01-15T17:15:00+00:00"
    older = record(WEIGHED)
    newer = record(WEIGHED, facts={"measured_at": measured_at})

    # Putting it back is a later entry, about the same weight.
    undo(undo(newer))

    with session_factory() as session:
        found = service.get_event(session, older).undo

    assert found.reason == "newer_weighing"
    assert found.by_measured_at is not None
    assert found.by_measured_at.isoformat() == measured_at


def test_a_correction_stands_in_the_way_only_of_what_it_corrects(
    record: Record, state: Any
) -> None:
    first, second = record(WEIGHED), record(WEIGHED)
    corrected = record(
        WEIGHED,
        action="spool.tare_corrected",
        ends_undo={WEIGHT: "corrected"},
        corrects_event_id=second,
    )

    assert state(second) == (UndoAvailability.IMPOSSIBLE, "corrected", corrected)
    # Nobody corrected the first one: a newer weight came after it.
    assert state(first) == (UndoAvailability.IMPOSSIBLE, "newer_weighing", second)

    again = record(
        WEIGHED,
        action="spool.tare_corrected",
        ends_undo={WEIGHT: "corrected"},
        corrects_event_id=corrected,
    )

    # The last correction is the one that has to be undone first.
    assert state(second) == (UndoAvailability.IMPOSSIBLE, "corrected", again)
    assert state(first) == (UndoAvailability.IMPOSSIBLE, "newer_weighing", second)
