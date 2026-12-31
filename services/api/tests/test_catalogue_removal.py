"""When archiving and deleting for good are refused: printing, an open project, a plan."""

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.ai.models import Run
from filamentry.ai.tag_models import Proposal, Suggestion
from filamentry.core.database import unit_of_work
from filamentry.imports import service as imports
from filamentry.imports.contracts import ChannelRequirement, NewPlate, PlateContent
from filamentry.imports.models import Plate
from filamentry.library import service as library
from filamentry.library.contracts import LibraryQuery
from filamentry.planner import service as planner
from filamentry.planner.contracts import NewPlanItem, PlanFacts
from filamentry.printer.contents import contents_of, replace_contents
from filamentry.printer.contracts import AttemptOrigin, AttemptState
from filamentry.printer.models import Attempt
from tests.test_catalogue_support import BLACK, PRINTED_AT, MadeLibrary, MadeModel, made_library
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


def set_planned(monkeypatch: pytest.MonkeyPatch, model: MadeModel) -> None:
    facts = {model.model_id: PlanFacts(next_start_at=PRINTED_AT, has_started=False)}
    monkeypatch.setattr(planner, "plan_facts", lambda session, model_ids: facts)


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


def test_a_planned_model_is_refused_too(
    made_library: MadeLibrary,
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hook, comb = (made_library.add(name, BLACK) for name in ("Hook", "Comb"))
    set_planned(monkeypatch, hook)
    session.commit()

    answer = archive(client, hook.model_id, comb.model_id).json()

    assert answer["items"][0]["problem"]["code"] == "planned"
    assert archived_names(session) == {"Comb"}


# --- An undo that archives ------------------------------------------------------------------------


@pytest.fixture
def put_back(made_library: MadeLibrary, session: Session) -> UUID:
    """The entry "Put back 2 models", about Hook and Comb. Its undo archives both again."""
    model_ids = [made_library.add(name, BLACK).model_id for name in ("Hook", "Comb")]
    library.bulk_archive(session, OWNER, model_ids, True)
    event_id = library.bulk_archive(session, OWNER, model_ids, False).event_id
    assert event_id is not None
    session.commit()

    return event_id


def undo(client: TestClient, event_id: UUID | str, **options: Any) -> Any:
    return client.post(f"/api/v1/library/undo/{event_id}", **options)


def test_an_undo_archives_again_and_a_repeat_changes_nothing(
    put_back: UUID, client: TestClient, session: Session
) -> None:
    headers = {"Idempotency-Key": "undo-hook-comb-1"}

    first = undo(client, put_back, headers=headers)
    again = undo(client, put_back, headers=headers)

    assert (first.status_code, first.json()) == (200, again.json())
    assert archived_names(session) == {"Hook", "Comb"}

    undo(client, first.json()["event_id"])
    assert archived_names(session) == set()


@pytest.mark.parametrize("reason", ["printing_now", "planned"])
def test_an_undo_archives_no_model_that_cannot_be_archived_now(
    made_library: MadeLibrary,
    put_back: UUID,
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
    reason: str,
) -> None:
    comb = made_library.models[1]

    if reason == "planned":
        set_planned(monkeypatch, comb)
    else:
        print_of(session, comb, AttemptState.RUNNING)
        session.commit()

    refused = undo(client, put_back)

    assert (refused.status_code, refused.json()["code"]) == (409, reason)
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


def suggest(session: Session, model: MadeModel) -> None:
    """A tag by a rule, and an older proposal by AI."""
    run = Run(
        feature="tags",
        status="succeeded",
        provider_kind="fake",
        sample=False,
        request={},
        inputs={},
        correlation_id="test",
    )
    session.add(run)
    session.flush()
    session.add_all(
        [
            Suggestion(
                model_id=model.model_id,
                maker="rule",
                state="open",
                tag="small",
                normalised="small",
                reason={},
                fingerprint={},
                sample=False,
                is_automatic=False,
                is_kept=False,
            ),
            Proposal(
                run_id=run.id,
                kind="tag",
                model_id=model.model_id,
                value={},
                normalised="small",
                based_on={},
                evidence={},
                provider_kind="fake",
                sample=False,
                status="pending",
                automatic=False,
                correlation_id="test",
            ),
        ]
    )


def test_what_ai_suggested_for_a_model_goes_with_it(
    made_library: MadeLibrary, client: TestClient, session: Session
) -> None:
    """The library may not call ``ai``: it announces the deletion (``modules.py``)."""
    hook, box = (made_library.add(name, BLACK) for name in ("Hook", "Box"))
    suggest(session, hook)
    suggest(session, box)
    library.set_archived(session, OWNER, hook.model_id, True)
    session.commit()

    assert client.delete(f"{URL}/models/{hook.model_id}").status_code == 200

    for table in (Suggestion, Proposal):
        assert session.scalars(select(table.model_id)).all() == [box.model_id]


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


def on_the_planning_list(session: Session, model: MadeModel) -> UUID:
    """The open project of the model."""
    plate_id = imports.create_plate(
        session,
        OWNER,
        NewPlate(
            model_id=model.model_id,
            name="Plate 1",
            contents=(PlateContent(model.revisions[None], 1),),
            channels=(ChannelRequirement(1, *BLACK, None, Decimal(10)),),
            duration_s=3600,
        ),
    )

    return planner.add_item(session, OWNER, NewPlanItem(model.model_id, (plate_id,))).project_id


def stop_project(session: Session, project_id: UUID) -> None:
    version = planner.preview_stop(session, project_id).version
    planner.stop_project(session, OWNER, project_id, version=version)


def test_a_model_in_an_open_project_is_not_deleted_until_that_is_stopped(
    made_library: MadeLibrary, client: TestClient, session: Session
) -> None:
    """D1, criterion 52: also through the API, and archiving it is allowed."""
    hook = made_library.add("Hook", BLACK)
    project_id = on_the_planning_list(session, hook)
    library.set_archived(session, OWNER, hook.model_id, True)
    session.commit()

    preview = client.get(f"{URL}/models/{hook.model_id}/deletion").json()
    refused = client.delete(f"{URL}/models/{hook.model_id}")

    assert preview["refusal"] == {
        "code": "open_project",
        "detail": "It's in an open project. Stop the project first, then delete it.",
    }
    assert (refused.status_code, refused.json()["code"]) == (409, "open_project")
    assert archived_names(session) == {"Hook"}
    assert session.scalar(select(func.count()).select_from(Plate)) == 1

    stop_project(session, project_id)
    session.commit()

    assert client.delete(f"{URL}/models/{hook.model_id}").status_code == 200
    assert archived_names(session) == set()


def test_the_reasons_not_to_delete_come_one_by_one(
    made_library: MadeLibrary,
    client: TestClient,
    session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """D1: printing first, then the project, then the plan."""
    hook = made_library.add("Hook", BLACK)
    project_id = on_the_planning_list(session, hook)
    set_planned(monkeypatch, hook)
    library.set_archived(session, OWNER, hook.model_id, True)
    attempt = print_of(session, hook, AttemptState.RUNNING)
    session.commit()

    def reason() -> str:
        code: str = client.delete(f"{URL}/models/{hook.model_id}").json()["code"]

        return code

    assert reason() == "printing_now"

    attempt.state = AttemptState.SUCCEEDED
    session.commit()
    assert reason() == "open_project"

    stop_project(session, project_id)
    session.commit()
    assert reason() == "planned"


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


@pytest.mark.parametrize("change", ["archive", "undo", "delete"])
def test_a_print_that_is_linked_meanwhile_still_stops_it(
    made_library: MadeLibrary,
    client: TestClient,
    session: Session,
    session_factory: sessionmaker[Session],
    change: str,
) -> None:
    hook = made_library.add("Hook", BLACK)

    if change != "archive":
        library.set_archived(session, OWNER, hook.model_id, True)

    put_back = None

    if change == "undo":
        put_back = library.set_archived(session, OWNER, hook.model_id, False)

    session.commit()

    def remove() -> Any:
        if put_back is not None:
            return undo(client, put_back).json()

        if change == "delete":
            return client.delete(f"{URL}/models/{hook.model_id}").json()

        return archive(client, hook.model_id).json()["items"][0]["problem"]

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as tracker:
            print_of(tracker, hook, AttemptState.RUNNING)
            removing = pool.submit(remove)
            wait_until_blocked(session_factory)

        assert removing.result(timeout=30)["code"] == "printing_now"
