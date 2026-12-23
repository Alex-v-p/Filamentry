"""Archiving and deleting for good are refused while a model is printing (C13, C14)."""

from collections.abc import Collection, Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import Actor
from filamentry.core.errors import ConflictError
from filamentry.imports.models import Plate
from filamentry.library import service as library
from filamentry.library.contracts import BulkItem, BulkResult, DeletionPreview
from filamentry.printer.contents import contents_of, replace_contents
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt
from tests.test_catalogue_support import BLACK, MadeLibrary, MadeModel, made_library

__all__ = ["made_library"]

pytestmark = pytest.mark.postgres

URL = "/api/v1/catalogue"


@pytest.fixture
def archiving(made_library: MadeLibrary, monkeypatch: pytest.MonkeyPatch) -> MadeLibrary:
    """The library's part of archiving and deleting, as its contract says it."""

    def bulk_archive(
        session: Session, actor: Actor, model_ids: Sequence[UUID], archived: bool
    ) -> BulkResult:
        made_library.archived.append((list(model_ids), archived))
        names = {one.model_id: one.name for one in made_library.models}

        return BulkResult(tuple(BulkItem(one, names.get(one)) for one in model_ids), uuid4())

    def deletion_preview(
        session: Session, model_id: UUID, *, still_used: Collection[UUID] = ()
    ) -> DeletionPreview:
        return DeletionPreview(model_id, "Hook", 0, 1, 1, (), (), False)

    monkeypatch.setattr(library, "bulk_archive", bulk_archive)
    monkeypatch.setattr(library, "deletion_preview", deletion_preview)

    return made_library


def print_of(session: Session, model: MadeModel, state: AttemptState) -> Attempt:
    attempt = Attempt(origin=AttemptOrigin.MANUAL, state=state, label="Hook", usage_lines=[])
    session.add(attempt)
    session.flush()
    replace_contents(session, attempt, {model.revisions[None]: 1}, known=True)

    return attempt


def archive(client: TestClient, *model_ids: UUID, archived: bool = True, **options: Any) -> Any:
    body = {"model_ids": [str(one) for one in model_ids], "archived": archived}

    return client.post(f"{URL}/archive", json=body, **options)


# --- Archiving ------------------------------------------------------------------------------------


def test_c13_only_the_model_that_is_printing_is_refused(
    archiving: MadeLibrary, client: TestClient, session: Session
) -> None:
    hook, comb, rail = (archiving.add(name, BLACK) for name in ("Hook", "Comb", "Rail"))
    print_of(session, hook, AttemptState.RUNNING)
    # A print that only waits for its result is no reason.
    print_of(session, comb, AttemptState.SUCCEEDED)
    session.commit()

    answer = archive(client, comb.model_id, hook.model_id, rail.model_id).json()

    assert [(item["name"], item["state"]) for item in answer["items"]] == [
        ("Comb", "done"),
        ("Hook", "refused"),
        ("Rail", "done"),
    ]
    assert answer["items"][1]["problem"]["code"] == "printing_now"
    assert archiving.archived == [([comb.model_id, rail.model_id], True)]


def test_when_none_can_be_archived_nothing_is_written(
    archiving: MadeLibrary, client: TestClient, session: Session
) -> None:
    hook = archiving.add("Hook", BLACK)
    print_of(session, hook, AttemptState.RUNNING)
    session.commit()

    answer = archive(client, hook.model_id).json()

    assert (answer["items"][0]["state"], answer["event_id"]) == ("refused", None)
    assert archiving.archived == []


def test_putting_back_is_never_refused_and_a_repeat_changes_nothing(
    archiving: MadeLibrary, client: TestClient, session: Session
) -> None:
    hook = archiving.add("Hook", BLACK)
    print_of(session, hook, AttemptState.RUNNING)
    session.commit()
    headers = {"Idempotency-Key": "put-back-1"}

    first = archive(client, hook.model_id, archived=False, headers=headers)
    again = archive(client, hook.model_id, archived=False, headers=headers)

    assert first.json() == again.json()
    assert archiving.archived == [([hook.model_id], False)]


# --- Deleting for good ----------------------------------------------------------------------------


def test_c14_a_model_goes_with_its_plates_and_its_print_keeps_the_names(
    archiving: MadeLibrary,
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hook = archiving.add("Hook", BLACK)
    archiving.plate(hook, "1", {BLACK: "10"})
    attempt = print_of(session, hook, AttemptState.SUCCEEDED)
    session.commit()
    deleted: list[UUID] = []
    monkeypatch.setattr(
        library,
        "delete_model",
        lambda session, actor, model_id, *, still_used=(): deleted.append(model_id),
    )

    answer = client.delete(f"{URL}/models/{hook.model_id}")

    assert answer.json() == {"id": str(hook.model_id)}
    assert deleted == [hook.model_id]
    session.expire_all()
    assert session.scalar(select(func.count()).select_from(Plate)) == 0
    [row] = contents_of(session, attempt.id)
    assert (row.model_name, row.revision_label) == ("Hook", "1")


def test_a_printing_model_is_not_deleted_and_says_why(
    archiving: MadeLibrary, client: TestClient, session: Session
) -> None:
    hook = archiving.add("Hook", BLACK)
    print_of(session, hook, AttemptState.RUNNING)
    session.commit()

    preview = client.get(f"{URL}/models/{hook.model_id}/deletion").json()
    refused = client.delete(f"{URL}/models/{hook.model_id}")

    assert preview["refusal"]["code"] == "printing_now"
    assert (refused.status_code, refused.json()["code"]) == (409, "printing_now")


def test_what_the_library_refuses_leaves_everything_as_it_was(
    archiving: MadeLibrary,
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hook = archiving.add("Hook", BLACK)
    archiving.plate(hook, "1", {BLACK: "10"})
    session.commit()

    def refuse(*_: Any, **__: Any) -> None:
        raise ConflictError("Archive this model first.", code="not_archived")

    monkeypatch.setattr(library, "delete_model", refuse)

    assert client.delete(f"{URL}/models/{hook.model_id}").status_code == 409
    session.expire_all()
    assert session.scalar(select(func.count()).select_from(Plate)) == 1


def test_the_names_of_a_print_are_those_of_its_time_until_they_are_kept(
    archiving: MadeLibrary, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    hook = archiving.add("Hook", BLACK)
    attempt = print_of(session, hook, AttemptState.SUCCEEDED)
    revision_id = hook.revisions[None]
    monkeypatch.setattr(library, "revision_refs", lambda session, ids: {})

    # The model is gone, and the copies are corrected.
    replace_contents(session, attempt, {revision_id: 2}, known=True)

    [row] = contents_of(session, attempt.id)
    assert (row.model_name, row.copies) == ("Hook", 2)
