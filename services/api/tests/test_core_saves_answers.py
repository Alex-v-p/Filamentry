"""What an error answer proves about the key of its request, and what is kept with that key."""

from collections.abc import Callable, Iterator
from typing import Annotated, Any
from uuid import UUID, uuid4

import pytest
from fastapi import Body, FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import SessionDep, get_engine, get_session_factory
from filamentry.core.errors import (
    DomainError,
    InvalidInputError,
    NotSignedInError,
    ServiceUnavailableError,
    TooManyRequestsError,
)
from filamentry.core.idempotency import IdempotencyKey, UnsavedRequest, run_once
from filamentry.core.settings import get_settings
from filamentry.main import create_app

Factory = sessionmaker[Session]

MODELS = "/api/v1/library/models"
TYPED = "typed-by-the-owner"


class Saved(BaseModel):
    number: int


@pytest.fixture
def key() -> str:
    return str(uuid4())


@pytest.fixture
def decide() -> list[DomainError]:
    """What the work of the synthetic route raises; empty means that it saves."""
    return []


@pytest.fixture
def app(session_factory: Factory, decide: list[DomainError]) -> FastAPI:
    app = create_app()

    @app.post("/work")
    def work(
        session: SessionDep,
        key: IdempotencyKey,
        amount: Annotated[int, Body(ge=0)],
        target: Annotated[UUID | None, Body()] = None,
    ) -> Saved:
        def operation() -> Saved:
            if decide:
                raise decide[0]

            return Saved(number=amount)

        return run_once(
            session,
            scope="test.work",
            key=key,
            request={"amount": amount, "target": target},
            result_type=Saved,
            operation=operation,
        )

    @app.post("/api/v1/auth/work")
    def sign_in_work(key: IdempotencyKey, password: Annotated[str, Body(min_length=50)]) -> None:
        raise AssertionError("The password in the test is too short to get here.")

    return app


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client


def _work(client: TestClient, key: str, body: dict[str, Any] | None = None) -> Any:
    return client.post("/work", json=body or {"amount": 1}, headers={"Idempotency-Key": key})


def _outcome(client: TestClient, key: str) -> Any:
    return client.post(f"/api/v1/system/saves/{key}/outcome").json()


# --- Which answers end the key ------------------------------------------------------------------


@pytest.mark.postgres
def test_a_refusal_of_the_change_ends_the_key(
    client: TestClient, decide: list[DomainError], key: str
) -> None:
    decide.append(InvalidInputError("That does not fit."))
    refusal = _work(client, key).json()
    decide.clear()

    assert refusal["about_key"] is True
    assert _work(client, key).json()["code"] == "request_closed"
    assert _outcome(client, key) == {"state": "refused", "result": None, "problem": refusal}


@pytest.mark.postgres
@pytest.mark.parametrize(
    "error",
    [
        NotSignedInError("Sign in."),
        TooManyRequestsError("Wait."),
        ServiceUnavailableError("AI is busy."),
    ],
)
def test_an_answer_that_may_change_leaves_the_key_open(
    client: TestClient,
    session_factory: Factory,
    decide: list[DomainError],
    key: str,
    error: DomainError,
) -> None:
    decide.append(error)
    answer = _work(client, key)
    decide.clear()

    assert answer.json()["about_key"] is False

    with session_factory() as session:
        assert session.get(UnsavedRequest, key) is None

    assert _work(client, key).status_code == 200


@pytest.mark.postgres
def test_a_key_with_other_values_says_nothing_about_the_first_save(
    client: TestClient, key: str
) -> None:
    _work(client, key)
    reused = _work(client, key, {"amount": 2}).json()

    assert (reused["code"], reused["about_key"]) == ("idempotency_key_reused", False)
    assert _outcome(client, key)["result"] == {"number": 1}


@pytest.mark.postgres
def test_an_answer_does_not_claim_what_could_not_be_kept(
    client: TestClient,
    decide: list[DomainError],
    monkeypatch: pytest.MonkeyPatch,
    key: str,
) -> None:
    decide.append(InvalidInputError("That does not fit."))
    monkeypatch.setattr("filamentry.core.idempotency.REFUSAL_LOCK_TIMEOUT", "not a duration")

    assert _work(client, key).json()["about_key"] is False


@pytest.mark.postgres
def test_an_answer_before_the_key_was_read_is_not_about_it(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch, key: str
) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", "synthetic-setup-code")
    get_settings.cache_clear()
    headers = {"Origin": "https://testserver", "Idempotency-Key": key}

    with TestClient(create_app(), base_url="https://testserver", headers=headers) as browser:
        # Both also hold a mistake, which is not told or kept before the session check.
        signed_out = browser.post(MODELS, json={})
        browser.post(
            "/api/v1/auth/setup",
            json={"setup_token": "synthetic-setup-code", "password": "synthetic-password"},
        )
        without_token = browser.post(MODELS, json={})

    assert (signed_out.status_code, signed_out.json()["about_key"]) == (401, False)
    assert (without_token.status_code, without_token.json()["about_key"]) == (403, False)

    with session_factory() as session:
        assert session.get(UnsavedRequest, key) is None


# --- Mistakes in fields -------------------------------------------------------------------------


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"amount": TYPED}, "amount"),
        ({"amount": 1, "target": TYPED}, "target"),
    ],
)
def test_a_field_mistake_is_kept_without_what_was_typed(
    client: TestClient, key: str, body: dict[str, Any], field: str
) -> None:
    refusal = _work(client, key, body)
    outcome = _outcome(client, key)

    assert (refusal.status_code, refusal.json()["about_key"]) == (422, True)
    assert outcome["problem"] == refusal.json()
    assert [mistake["field"] for mistake in outcome["problem"]["errors"]] == [field]
    assert "found `" not in str(outcome)
    assert TYPED not in str(outcome)
    assert _work(client, key).json()["code"] == "request_closed"


@pytest.mark.postgres
def test_a_field_mistake_with_a_saved_key_does_not_hide_the_save(
    client: TestClient, key: str
) -> None:
    _work(client, key)

    assert _work(client, key, {"amount": -1}).json()["about_key"] is False
    assert _outcome(client, key)["state"] == "done"


@pytest.mark.postgres
def test_a_mistake_in_a_password_is_never_kept(
    client: TestClient, session_factory: Factory, key: str
) -> None:
    answer = client.post(
        "/api/v1/auth/work", json="synthetic-password", headers={"Idempotency-Key": key}
    )

    assert (answer.status_code, answer.json()["about_key"]) == (422, False)

    with session_factory() as session:
        assert session.get(UnsavedRequest, key) is None


# --- The key comes first ------------------------------------------------------------------------


@pytest.mark.postgres
def test_an_ended_key_is_told_before_a_mistake_in_a_field(client: TestClient, key: str) -> None:
    _outcome(client, key)

    assert _work(client, key, {"amount": -1}).json()["code"] == "request_closed"


@pytest.mark.postgres
def test_a_repeat_gets_its_answer_when_the_state_would_refuse_it_now(
    client: TestClient, decide: list[DomainError], key: str
) -> None:
    first = _work(client, key)
    decide.append(InvalidInputError("Too late for this."))

    assert _work(client, key).json() == first.json()


@pytest.mark.postgres
def test_a_repeated_edit_is_not_refused_for_its_old_version(client: TestClient, key: str) -> None:
    settings = "/api/v1/spools/settings"
    version = client.get(settings).json()["version"]
    edit = {"low_stock_g": "150", "version": version}

    first = client.put(settings, json=edit, headers={"Idempotency-Key": key})
    repeated = client.put(settings, json=edit, headers={"Idempotency-Key": key})
    other = client.put(settings, json=edit, headers={"Idempotency-Key": str(uuid4())})

    assert first.status_code == repeated.status_code == 200
    assert repeated.json() == first.json()
    assert other.json()["code"] == "changed_elsewhere"


# --- Without a database -------------------------------------------------------------------------


@pytest.fixture
def without_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing listens on port 1."""
    monkeypatch.setenv("FILAMENTRY_DATABASE_URL", "postgresql+psycopg://test@127.0.0.1:1/test")
    get_settings.cache_clear()
    get_engine.cache_clear()
    get_session_factory.cache_clear()


@pytest.mark.parametrize(
    "request_something",
    [
        lambda client: client.get("/health/ready"),
        lambda client: client.get(MODELS),
        lambda client: client.post(
            MODELS, json={"name": "Cable comb"}, headers={"Idempotency-Key": str(uuid4())}
        ),
    ],
)
def test_a_database_outage_has_its_own_answer(
    without_database: None, request_something: Callable[[TestClient], Any]
) -> None:
    answer = request_something(TestClient(create_app(), raise_server_exceptions=False))

    assert (answer.status_code, answer.json()["code"]) == (503, "database_unavailable")
    assert answer.json()["about_key"] is False
