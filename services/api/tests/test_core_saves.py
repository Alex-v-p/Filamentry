"""What a page learns about a save that got no answer, with real, separate transactions."""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import OWNER
from filamentry.core import database, idempotency
from filamentry.core.database import unit_of_work
from filamentry.core.errors import ConflictError, Problem
from filamentry.core.idempotency import (
    IdempotencyRecord,
    NoResult,
    SaveState,
    UnsavedRequest,
    look_up_save,
    run_once,
)
from filamentry.core.settings import get_settings
from filamentry.library import service as library
from filamentry.library.contracts import NewModel
from filamentry.main import create_app

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]

MODELS = "/api/v1/library/models"


@pytest.fixture
def key() -> str:
    return str(uuid4())


def _save_model(client: TestClient, key: str, name: str = "Cable comb") -> Any:
    return client.post(MODELS, json={"name": name}, headers={"Idempotency-Key": key})


def _refused_change(client: TestClient, key: str) -> Any:
    """A change to a model that does not exist."""
    return client.put(
        f"{MODELS}/{uuid4()}/favourite", json={"favourite": True}, headers={"Idempotency-Key": key}
    )


def _outcome(client: TestClient, key: str) -> dict[str, Any]:
    answer = client.post(f"/api/v1/system/saves/{key}/outcome")
    assert answer.status_code == 200, answer.text

    return dict(answer.json())


def _model_names(client: TestClient) -> list[str]:
    return sorted(item["name"] for item in client.get(MODELS).json()["items"])


def _create(session: Session, key: str, name: str = "Cable comb", scope: str = "test") -> NoResult:
    """The same work as a request, in a transaction the test controls."""

    def create() -> NoResult:
        library.create_model(session, OWNER, NewModel(name))

        return NoResult()

    return run_once(
        session,
        scope=scope,
        key=key,
        request={"name": name},
        result_type=NoResult,
        operation=create,
    )


# --- Done, working, closed ----------------------------------------------------------------------


def test_a_saved_request_is_done_with_its_result(client: TestClient, key: str) -> None:
    saved = _save_model(client, key).json()

    assert _outcome(client, key) == {"state": "done", "result": saved, "problem": None}
    assert _save_model(client, key).json() == saved
    assert _model_names(client) == ["Cable comb"]


def test_a_slow_first_request_is_working_until_it_is_done(
    client: TestClient, session_factory: Factory, key: str
) -> None:
    with unit_of_work(session_factory) as slow:
        _create(slow, key)

        assert _outcome(client, key)["state"] == "working"
        # Asking changed nothing: the save can still finish.

    assert _outcome(client, key)["state"] == "done"
    assert _model_names(client) == ["Cable comb"]


def test_a_late_first_request_changes_nothing_after_closed(client: TestClient, key: str) -> None:
    assert _outcome(client, key) == {"state": "closed", "result": None, "problem": None}

    late = _save_model(client, key)

    assert (late.status_code, late.json()["code"]) == (409, "request_closed")
    assert _model_names(client) == []
    # Being late is not the reason nothing was saved.
    assert _outcome(client, key)["state"] == "closed"


def test_a_corrected_save_after_closed_is_the_only_one(client: TestClient, key: str) -> None:
    _outcome(client, key)

    assert _save_model(client, str(uuid4()), "Cable comb, wide").status_code == 201
    assert _save_model(client, key).status_code == 409
    assert _model_names(client) == ["Cable comb, wide"]


def test_a_repeat_waits_for_the_first_and_gets_its_answer(
    session_factory: Factory, key: str
) -> None:
    def repeat() -> None:
        with unit_of_work(session_factory) as second:
            _create(second, key)

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as first:
            _create(first, key)
            repeating = pool.submit(repeat)

        repeating.result(timeout=10)

    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(IdempotencyRecord)) == 1
        assert session.scalar(text("SELECT count(*) FROM library_models")) == 1


def test_a_restart_during_the_save_leaves_nothing_and_closes_the_key(
    client: TestClient, session_factory: Factory, key: str
) -> None:
    interrupted = session_factory()
    _create(interrupted, key)
    interrupted.flush()
    process = interrupted.scalar(select(func.pg_backend_pid()))

    with session_factory() as other:
        other.execute(select(func.pg_terminate_backend(process, 5000)))

    with pytest.raises(DBAPIError):
        interrupted.commit()
    interrupted.close()

    # As after a restart: new connections, and only what the database kept.
    database.get_engine().dispose()

    assert _outcome(client, key)["state"] == "closed"
    assert _model_names(client) == []


def test_a_save_before_a_restart_is_still_done(client: TestClient, key: str) -> None:
    _save_model(client, key)
    database.get_engine().dispose()

    with TestClient(create_app()) as restarted:
        assert _outcome(restarted, key)["state"] == "done"


def test_an_upload_is_working_while_its_files_are_stored(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    heard = []
    store = library.store_file

    def store_slowly(*arguments: Any) -> Any:
        with unit_of_work(session_factory) as session:
            heard.append(look_up_save(session, key).state)

        return store(*arguments)

    monkeypatch.setattr(library, "store_file", store_slowly)
    uploaded = client.post(
        "/api/v1/imports/uploads",
        files=[("files", ("notes.txt", b"synthetic"))],
        headers={"Idempotency-Key": key},
    )

    assert uploaded.status_code == 201
    assert heard == [SaveState.WORKING]
    assert _outcome(client, key)["state"] == "done"


def test_a_key_belongs_to_one_scope(session_factory: Factory, key: str) -> None:
    with unit_of_work(session_factory) as session:
        _create(session, key)

    with unit_of_work(session_factory) as session, pytest.raises(ConflictError) as refused:
        _create(session, key, scope="other")

    assert refused.value.code == "idempotency_key_reused"


# --- Refused ------------------------------------------------------------------------------------


def test_a_refused_request_is_looked_up_with_its_reason(client: TestClient, key: str) -> None:
    refusal = _refused_change(client, key)
    outcome = _outcome(client, key)

    assert refusal.status_code == 404
    assert (outcome["state"], outcome["problem"]) == ("refused", refusal.json())
    assert _outcome(client, key) == outcome


def test_nothing_is_saved_under_a_key_after_the_page_heard_refused(
    client: TestClient, key: str
) -> None:
    _refused_change(client, key)
    _outcome(client, key)

    assert _save_model(client, key).json()["code"] == "request_closed"
    assert _outcome(client, key)["problem"]["code"] == "not_found"


def test_nothing_is_saved_under_a_key_after_a_refusal(client: TestClient, key: str) -> None:
    """Also when nobody looked it up: the page heard the refusal itself and moved on."""
    refusal = _refused_change(client, key).json()
    late = _save_model(client, key).json()

    assert (late["code"], late["about_key"]) == ("request_closed", True)
    assert _model_names(client) == []
    assert _outcome(client, key)["problem"] == refusal


def test_a_reused_key_does_not_hide_the_save_it_belongs_to(client: TestClient, key: str) -> None:
    _save_model(client, key)

    assert _save_model(client, key, "Another").json()["code"] == "idempotency_key_reused"
    assert _outcome(client, key)["state"] == "done"


@pytest.fixture
def before_the_reason_is_kept(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Any]]:
    """Runs steps after a refused request rolled back and before its reason is stored."""
    steps: list[Any] = []
    keep = idempotency.remember_refusal

    def steps_first(key: str, problem: Problem) -> None:
        for step in steps:
            step()

        keep(key, problem)

    monkeypatch.setattr(idempotency, "remember_refusal", steps_first)
    yield steps


def test_a_look_up_between_rollback_and_reason_stays_true(
    client: TestClient,
    session_factory: Factory,
    before_the_reason_is_kept: list[Any],
    key: str,
) -> None:
    heard = []

    def look_up() -> None:
        with unit_of_work(session_factory) as session:
            heard.append(look_up_save(session, key).state)

    before_the_reason_is_kept.append(look_up)
    _refused_change(client, key)

    # Nothing was saved and nothing will be; the next look-up also has the reason.
    assert heard == [SaveState.CLOSED]
    assert _outcome(client, key)["problem"]["code"] == "not_found"
    assert _save_model(client, key).json()["code"] == "request_closed"


def test_a_reason_waits_for_a_look_up_that_is_still_busy(
    client: TestClient, session_factory: Factory, key: str
) -> None:
    problem = Problem(title="Not found", status=404, code="not_found", detail="Gone.")

    with ThreadPoolExecutor(max_workers=1) as pool:
        with unit_of_work(session_factory) as looking:
            assert look_up_save(looking, key).state is SaveState.CLOSED
            keeping = pool.submit(idempotency.remember_refusal, key, problem)

            with pytest.raises(TimeoutError):
                keeping.result(timeout=0.3)

        keeping.result(timeout=10)

    outcome = _outcome(client, key)

    assert (outcome["state"], outcome["problem"]["code"]) == ("refused", "not_found")


def test_a_repeat_that_takes_long_does_not_hold_up_the_refusal(
    client: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    monkeypatch.setattr(idempotency, "REFUSAL_LOCK_TIMEOUT", "50ms")
    problem = Problem(title="Not found", status=404, code="not_found", detail="Gone.")

    with unit_of_work(session_factory) as repeating:
        _create(repeating, key)
        idempotency.remember_refusal(key, problem)

    assert _outcome(client, key)["state"] == "done"


def test_a_repeat_between_rollback_and_reason_counts(
    client: TestClient,
    session_factory: Factory,
    before_the_reason_is_kept: list[Any],
    key: str,
) -> None:
    def repeat() -> None:
        with unit_of_work(session_factory) as session:
            _create(session, key)

    before_the_reason_is_kept.append(repeat)
    _refused_change(client, key)

    assert _outcome(client, key)["state"] == "done"


# --- Who may ask, and what is never kept --------------------------------------------------------


@pytest.mark.parametrize("bad_key", ["short", "x" * 201, "with%20space", "null%00byte"])
def test_an_impossible_key_is_refused(client: TestClient, bad_key: str) -> None:
    assert client.post(f"/api/v1/system/saves/{bad_key}/outcome").status_code == 422


def _set_up(client: TestClient, body: dict[str, str]) -> Any:
    """With a key of its own, which setup does keep."""
    headers = {"Idempotency-Key": str(uuid4())}

    return client.post("/api/v1/auth/setup", json=body, headers=headers)


def test_without_a_session_nothing_is_told_or_kept(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", "synthetic-setup-code")
    get_settings.cache_clear()
    headers = {"Origin": "https://testserver", "Idempotency-Key": key}

    with TestClient(create_app(), base_url="https://testserver", headers=headers) as stranger:
        wrong_code = {"setup_token": "wrong-setup-code", "password": "synthetic-password"}

        assert stranger.post(f"/api/v1/system/saves/{key}/outcome").status_code == 401
        assert _save_model(stranger, key).status_code == 401
        assert _set_up(stranger, wrong_code).status_code == 422

        right_code = {**wrong_code, "setup_token": "synthetic-setup-code"}
        assert _set_up(stranger, right_code).status_code == 200
        # Signed in, but without the CSRF token.
        assert stranger.post(f"/api/v1/system/saves/{key}/outcome").status_code == 403

    with session_factory() as session:
        assert key not in session.scalars(select(UnsavedRequest.key)).all()
        assert key not in session.scalars(select(IdempotencyRecord.key)).all()
