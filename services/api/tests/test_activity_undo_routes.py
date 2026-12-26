"""Undoing from the history: any module that registers a handler gets the preview and the refusals.

The handler here belongs to a made-up module, "box", with one value. It works like a real one: it
asks the history whether it may, compares the present value and records its own entry.
"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from filamentry.activity import service
from filamentry.activity.contracts import (
    CHANGED_SINCE,
    OWNER,
    ActivityEvent,
    Actor,
    UndoRule,
)
from filamentry.activity.sentences import change
from filamentry.core.errors import ConflictError
from filamentry.core.ids import new_id
from filamentry.core.undo import UndoEffect, UndoHandler, UndoRegistry
from tests.test_activity_history_support import (
    ACTIVITY,
    Factory,
    ask,
    entry,
    record,
    registered,
)
from tests.test_library_api import create

pytestmark = pytest.mark.postgres

BOX = new_id()
LABEL = f"box.label:{BOX}"


def _renamed(old: str, new: str) -> ActivityEvent:
    return ActivityEvent(
        OWNER,
        "box.renamed",
        "box",
        BOX,
        f"Renamed {old} to {new}",
        changes={"label": change(old, new)},
        undo=UndoRule(possible=True, depends_on=(LABEL,)),
        ends_undo={LABEL: CHANGED_SINCE},
    )


class _Boxes:
    """The table of the made-up module, with one box."""

    def label(self, session: Session) -> str:
        return str(session.execute(text("SELECT label FROM boxes")).scalar_one())

    def set_label(self, session: Session, label: str) -> None:
        session.execute(text("UPDATE boxes SET label = :label"), {"label": label})

    def undo(self, session: Session, actor: Actor, event_id: UUID) -> UndoEffect:
        # It takes its own lock before that on the entry, as the library does.
        session.execute(text("SELECT label FROM boxes FOR UPDATE"))
        undone = service.require_undoable(session, event_id)
        values = undone.changes["label"]

        if self.label(session) != values["to"]:
            raise ConflictError(
                "This can't be undone any more.",
                code="cannot_be_undone",
                context={"reason": CHANGED_SINCE, "by_event_id": None},
            )

        self.set_label(session, values["from"])
        words = service.undo_text(session, event_id)
        changes = {"label": change(values["to"], values["from"])}
        new_entry = service.record(
            session,
            ActivityEvent(
                actor,
                "box.undone",
                "box",
                BOX,
                sentence=words.sentence,
                detail=words.detail,
                changes=changes,
                undoes_event_id=event_id,
            ),
        )

        return UndoEffect(new_entry, changes, {"boxes": 1})

    def preview(self, session: Session, event_id: UUID) -> UndoEffect:
        """Careless on purpose: it does the undo and leaves taking it back to the history."""
        return replace(self.undo(session, OWNER, event_id), event_id=None)


@pytest.fixture
def boxes(client: TestClient, session_factory: Factory) -> Iterator[_Boxes]:
    module = _Boxes()
    registry = UndoRegistry()
    registry.add(["box.renamed"], UndoHandler(preview=module.preview, undo=module.undo))

    with session_factory.begin() as session:
        session.execute(text("DROP TABLE IF EXISTS boxes"))
        session.execute(text("CREATE TABLE boxes (label text)"))
        session.execute(text("INSERT INTO boxes VALUES ('Lid')"))

    with registered(client, registry):
        yield module

    with session_factory.begin() as session:
        session.execute(text("DROP TABLE boxes"))


@pytest.fixture
def renamed(boxes: _Boxes, session_factory: Factory) -> UUID:
    """The box was called "Box" and is "Lid" now."""
    return record(session_factory, _renamed("Box", "Lid"))[0]


def _label(boxes: _Boxes, factory: Factory) -> str:
    with factory() as session:
        return boxes.label(session)


def _number_of_entries(client: TestClient) -> int:
    total = ask(client)["total"]
    assert isinstance(total, int)

    return total


def test_a_preview_says_what_the_undo_does_and_keeps_nothing(
    client: TestClient, session_factory: Factory, boxes: _Boxes, renamed: UUID
) -> None:
    preview = ask(client, f"/{renamed}/undo")

    assert preview == {
        "changes": {"label": {"from": "Lid", "to": "Box"}},
        "facts": {"boxes": 1},
    }
    assert _label(boxes, session_factory) == "Lid"
    assert _number_of_entries(client) == 1

    done = client.post(f"{ACTIVITY}/{renamed}/undo")

    assert done.status_code == 200
    assert {key: done.json()[key] for key in preview} == preview
    assert _label(boxes, session_factory) == "Box"
    assert entry(client, renamed)["result"] == "undone"
    assert entry(client, renamed)["undo"]["by_event_id"] == done.json()["event_id"]


def test_an_undo_is_undone_with_the_handler_of_the_first_entry(
    client: TestClient, session_factory: Factory, boxes: _Boxes, renamed: UUID
) -> None:
    undone = client.post(f"{ACTIVITY}/{renamed}/undo").json()["event_id"]

    assert entry(client, undone)["undo"]["availability"] == "possible"
    assert ask(client, f"/{undone}/undo")["changes"] == {"label": {"from": "Box", "to": "Lid"}}

    put_back = client.post(f"{ACTIVITY}/{undone}/undo")

    assert put_back.status_code == 200
    assert _label(boxes, session_factory) == "Lid"
    assert entry(client, renamed)["result"] == "succeeded"
    assert entry(client, renamed)["undo"]["availability"] == "possible"


def test_a_long_chain_of_undos_takes_no_more_queries_than_a_short_one(
    client: TestClient, session_factory: Factory, boxes: _Boxes, renamed: UUID
) -> None:
    def undo(event_id: str) -> str:
        return str(client.post(f"{ACTIVITY}/{event_id}/undo").json()["event_id"])

    def queries_of_preview(event_id: str) -> int:
        sent = []

        def note(*arguments: Any) -> None:
            sent.append(arguments[2])

        with session_factory() as session:
            engine = session.get_bind()

        event.listen(engine, "before_cursor_execute", note)

        try:
            ask(client, f"/{event_id}/undo")
        finally:
            event.remove(engine, "before_cursor_execute", note)

        return len(sent)

    last = undo(str(renamed))
    after_one = queries_of_preview(last)

    for _ in range(4):
        last = undo(last)

    assert _label(boxes, session_factory) == "Box"
    assert queries_of_preview(last) == after_one


def test_the_same_request_again_undoes_once(
    client: TestClient, session_factory: Factory, boxes: _Boxes, renamed: UUID
) -> None:
    key = {"Idempotency-Key": str(uuid4())}
    first, repeat = (client.post(f"{ACTIVITY}/{renamed}/undo", headers=key) for _ in range(2))

    assert (first.status_code, repeat.status_code) == (200, 200)
    assert repeat.json() == first.json()
    assert _number_of_entries(client) == 2

    # The outcome can be looked up after a lost answer.
    outcome = client.post(f"/api/v1/system/saves/{key['Idempotency-Key']}/outcome").json()
    assert (outcome["state"], outcome["result"]) == ("done", first.json())


def test_pressing_twice_makes_one_undo(
    client: TestClient, session_factory: Factory, boxes: _Boxes, renamed: UUID
) -> None:
    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = list(pool.map(lambda _: client.post(f"{ACTIVITY}/{renamed}/undo"), range(2)))

    [done] = [answer for answer in answers if answer.status_code == 200]
    [refused] = [answer for answer in answers if answer.status_code == 409]

    assert refused.json()["code"] == "already_undone"
    assert refused.json()["context"]["by_event_id"] == done.json()["event_id"]
    assert _label(boxes, session_factory) == "Box"
    assert _number_of_entries(client) == 2


def test_a_newer_value_refuses_both_and_is_named(
    client: TestClient, session_factory: Factory, boxes: _Boxes, renamed: UUID
) -> None:
    [newer] = record(session_factory, _renamed("Lid", "Crate"))

    with session_factory.begin() as session:
        boxes.set_label(session, "Crate")

    shown = entry(client, renamed)["undo"]
    assert (shown["availability"], shown["reason"]) == ("impossible", CHANGED_SINCE)
    assert shown["newer_changes"] == {"label": {"from": "Lid", "to": "Crate"}}

    for refused in (
        client.get(f"{ACTIVITY}/{renamed}/undo"),
        client.post(f"{ACTIVITY}/{renamed}/undo"),
    ):
        assert (refused.status_code, refused.json()["code"]) == (409, "cannot_be_undone")
        context = refused.json()["context"]
        assert (context["reason"], context["by_event_id"]) == (CHANGED_SINCE, str(newer))
        assert context["newer_changes"] == shown["newer_changes"]

    assert _label(boxes, session_factory) == "Crate"
    assert _number_of_entries(client) == 2


def test_a_change_that_nobody_recorded_is_refused_by_the_module_and_keeps_nothing(
    client: TestClient, session_factory: Factory, boxes: _Boxes, renamed: UUID
) -> None:
    with session_factory.begin() as session:
        boxes.set_label(session, "Crate")

    refused = client.post(f"{ACTIVITY}/{renamed}/undo")

    assert refused.json()["code"] == "cannot_be_undone"
    assert refused.json()["context"]["reason"] == CHANGED_SINCE
    assert _label(boxes, session_factory) == "Crate"
    assert _number_of_entries(client) == 1


def test_without_a_handler_nothing_about_undo_is_offered(
    client: TestClient, session_factory: Factory, boxes: _Boxes
) -> None:
    [other] = record(session_factory, replace(_renamed("a", "b"), action="box.painted"))

    undo = entry(client, other)["undo"]
    refused = client.post(f"{ACTIVITY}/{other}/undo")

    assert (undo["availability"], undo["reason"]) == ("impossible", "not_offered")
    assert refused.status_code == 409
    assert refused.json()["context"]["reason"] == "not_offered"


def test_an_entry_that_does_not_exist_cannot_be_undone(client: TestClient, boxes: _Boxes) -> None:
    assert client.get(f"{ACTIVITY}/{new_id()}/undo").status_code == 404
    assert client.post(f"{ACTIVITY}/{new_id()}/undo").status_code == 404


def test_a_real_change_of_a_model_is_undone_from_the_history(client: TestClient) -> None:
    """With the registry of the application itself."""
    model = create(client, "Comb")
    client.put(f"/api/v1/library/models/{model}/favourite", json={"favourite": True})
    [favourited] = ask(client, action="model.favourited")["items"]

    assert client.post(f"{ACTIVITY}/{favourited['id']}/undo").status_code == 200
    assert ask(client, action="library.undone")["total"] == 1
    assert entry(client, favourited["id"])["result"] == "undone"
