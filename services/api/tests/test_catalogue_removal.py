"""Archiving and deleting for good are refused while a model is printing (C13, C14)."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core.database import unit_of_work
from filamentry.imports.models import Plate
from filamentry.library import service as library
from filamentry.library.contracts import LibraryQuery
from filamentry.printer.contents import contents_of, replace_contents
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt
from tests.test_catalogue_support import BLACK, MadeLibrary, MadeModel, made_library
from tests.test_library_parts import wait_until_blocked

__all__ = ["made_library"]

pytestmark = pytest.mark.postgres

URL = "/api/v1/catalogue"


def archived_names(session: Session) -> set[str]:
    session.expire_all()
    found = library.ranked_models(session, LibraryQuery(archived_only=True)).model_ids

    return {model.name for model in library.model_summaries(session, found)}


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
    made_library: MadeLibrary, client: TestClient, session: Session
) -> None:
    hook, comb, rail = (made_library.add(name, BLACK) for name in ("Hook", "Comb", "Rail"))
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
    assert archived_names(session) == {"Comb", "Rail"}


def test_when_none_can_be_archived_nothing_is_written(
    made_library: MadeLibrary, client: TestClient, session: Session
) -> None:
    hook = made_library.add("Hook", BLACK)
    print_of(session, hook, AttemptState.RUNNING)
    session.commit()

    answer = archive(client, hook.model_id).json()

    assert (answer["items"][0]["state"], answer["event_id"]) == ("refused", None)
    assert archived_names(session) == set()


def test_putting_back_is_never_refused_and_a_repeat_changes_nothing(
    made_library: MadeLibrary, client: TestClient, session: Session
) -> None:
    hook = made_library.add("Hook", BLACK)
    library.set_archived(session, OWNER, hook.model_id, True)
    print_of(session, hook, AttemptState.RUNNING)
    session.commit()
    headers = {"Idempotency-Key": "put-back-1"}

    first = archive(client, hook.model_id, archived=False, headers=headers)
    again = archive(client, hook.model_id, archived=False, headers=headers)

    assert first.json() == again.json()
    assert first.json()["items"][0]["state"] == "done"
    assert archived_names(session) == set()


# --- Deleting for good ----------------------------------------------------------------------------


def test_c14_a_model_goes_with_its_plates_and_its_print_keeps_the_names(
    made_library: MadeLibrary, client: TestClient, session: Session
) -> None:
    hook = made_library.add("Hook", BLACK)
    made_library.plate(hook, "1", {BLACK: "10"})
    library.set_archived(session, OWNER, hook.model_id, True)
    attempt = print_of(session, hook, AttemptState.SUCCEEDED)
    session.commit()

    answer = client.delete(f"{URL}/models/{hook.model_id}")

    assert answer.json() == {"id": str(hook.model_id)}
    assert archived_names(session) == set()
    assert session.scalar(select(func.count()).select_from(Plate)) == 0
    [row] = contents_of(session, attempt.id)
    assert (row.model_name, row.revision_label) == ("Hook", "1")


def test_a_printing_model_is_not_deleted_and_says_why(
    made_library: MadeLibrary, client: TestClient, session: Session
) -> None:
    hook = made_library.add("Hook", BLACK)
    print_of(session, hook, AttemptState.RUNNING)
    session.commit()

    preview = client.get(f"{URL}/models/{hook.model_id}/deletion").json()
    refused = client.delete(f"{URL}/models/{hook.model_id}")

    assert preview["refusal"]["code"] == "printing_now"
    assert (refused.status_code, refused.json()["code"]) == (409, "printing_now")


def test_what_the_library_refuses_leaves_everything_as_it_was(
    made_library: MadeLibrary, client: TestClient, session: Session
) -> None:
    """The library only deletes an archived model, and says so after the plates were removed."""
    hook = made_library.add("Hook", BLACK)
    made_library.plate(hook, "1", {BLACK: "10"})
    session.commit()

    refused = client.delete(f"{URL}/models/{hook.model_id}")

    assert (refused.status_code, refused.json()["code"]) == (409, "not_archived")
    session.expire_all()
    assert session.scalar(select(func.count()).select_from(Plate)) == 1


def test_the_names_of_a_print_stay_when_its_copies_are_corrected_after_the_deletion(
    made_library: MadeLibrary, client: TestClient, session: Session
) -> None:
    hook = made_library.add("Hook", BLACK)
    revision_id = hook.revisions[None]
    library.set_archived(session, OWNER, hook.model_id, True)
    attempt = print_of(session, hook, AttemptState.SUCCEEDED)
    session.commit()
    client.delete(f"{URL}/models/{hook.model_id}")
    session.expire_all()

    replace_contents(session, attempt, {revision_id: 2}, known=True)

    [row] = contents_of(session, attempt.id)
    assert (row.model_name, row.copies) == ("Hook", 2)


# --- A print that starts at the same moment -------------------------------------------------------


@pytest.mark.parametrize("change", ["archive", "delete"])
def test_a_print_that_is_linked_meanwhile_still_stops_it(
    made_library: MadeLibrary,
    client: TestClient,
    session: Session,
    session_factory: sessionmaker[Session],
    change: str,
) -> None:
    hook = made_library.add("Hook", BLACK)

    if change == "delete":
        library.set_archived(session, OWNER, hook.model_id, True)

    session.commit()

    def remove() -> Any:
        if change == "delete":
            return client.delete(f"{URL}/models/{hook.model_id}").json()

        return archive(client, hook.model_id).json()["items"][0]["problem"]

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as tracker:
            print_of(tracker, hook, AttemptState.RUNNING)
            removing = pool.submit(remove)
            wait_until_blocked(session_factory)

        assert removing.result(timeout=30)["code"] == "printing_now"
