"""Setup and a new password without an answer: what their keys tell, and whom (D9, 58)."""

import json
import unicodedata
from collections.abc import Iterator
from datetime import timedelta
from hashlib import sha256
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.auth import jobs, service, setup_keys
from filamentry.auth.dependencies import SESSION_COOKIE
from filamentry.auth.models import SetupKey, SignInSession, Throttle
from filamentry.core.clock import utc_now
from filamentry.core.database import Base, unit_of_work
from filamentry.core.idempotency import IdempotencyRecord, UnsavedRequest, fingerprint, hold_key
from filamentry.core.settings import get_settings
from filamentry.main import create_app

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]

SETUP_CODE = "marker-setup-code"
PASSWORD = "marker-first-cafe\u0301"
NEW_PASSWORD = "marker-second-cafe\u0301"
WRONG_PASSWORD = "marker-wrong-cafe\u0301"
WRONG_CODE = "marker-wrong-code"


@pytest.fixture(autouse=True)
def sign_in_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", SETUP_CODE)
    get_settings.cache_clear()


def _device() -> TestClient:
    headers = {"Origin": "https://testserver"}

    return TestClient(create_app(), base_url="https://testserver", headers=headers)


@pytest.fixture
def device(session_factory: Factory) -> Iterator[TestClient]:
    with _device() as client:
        yield client


@pytest.fixture
def key() -> str:
    return str(uuid4())


def _post(client: TestClient, path: str, body: dict[str, str], key: str | None = None) -> Any:
    headers = {"Idempotency-Key": key} if key else {}
    answer = client.post(f"/api/v1/auth/{path}", json=body, headers=headers)

    if answer.status_code == 200 and answer.json()["csrf_token"]:
        client.headers["X-CSRF-Token"] = answer.json()["csrf_token"]

    return answer


def _set_up(client: TestClient, key: str, password: str = PASSWORD, code: str = SETUP_CODE) -> Any:
    return _post(client, "setup", {"setup_token": code, "password": password}, key)


def _sign_in(client: TestClient, password: str) -> Any:
    return _post(client, "sign-in", {"password": password})


def _change(client: TestClient, key: str, present: str, new: str) -> Any:
    body = {"current_password": present, "new_password": new}

    return _post(client, "change-password", body, key)


def _setup_outcome(client: TestClient, key: str) -> Any:
    return client.post(f"/api/v1/auth/setup/{key}/outcome")


def _save_outcome(client: TestClient, key: str) -> Any:
    return client.post(f"/api/v1/system/saves/{key}/outcome")


def _count(factory: Factory, table: type[Base]) -> int:
    with factory() as session:
        return session.execute(select(func.count()).select_from(table)).scalar_one()


def _stop_waiting(factory: Factory) -> None:
    with unit_of_work(factory) as session:
        session.execute(update(Throttle).values(blocked_until=utc_now()))


# --- Setup --------------------------------------------------------------------------------------


def test_a_finished_setup_is_told_without_signing_anybody_in(
    device: TestClient, session_factory: Factory, key: str
) -> None:
    assert _set_up(device, key).json()["state"] == "signed_in"

    # The answer never reached this browser.
    stranger = _device()
    assert _setup_outcome(stranger, key).json() == {"state": "done", "problem": None}

    # A repeat is not carried out, whatever it holds.
    repeat = _set_up(stranger, key, NEW_PASSWORD, WRONG_CODE)

    assert (repeat.status_code, repeat.json()["state"]) == (200, "signed_out")
    assert repeat.json()["csrf_token"] is None
    assert "set-cookie" not in repeat.headers
    assert SESSION_COOKIE not in stranger.cookies
    assert _count(session_factory, SignInSession) == 1
    assert _sign_in(stranger, NEW_PASSWORD).status_code == 401
    assert _sign_in(stranger, PASSWORD).status_code == 200


def test_a_wrong_code_is_counted_and_kept_with_its_key(
    device: TestClient, session_factory: Factory, key: str
) -> None:
    refused = _set_up(device, key, code=WRONG_CODE)

    assert (refused.status_code, refused.json()["code"]) == (422, "wrong_setup_code")
    assert refused.json()["about_key"] is True
    assert _setup_outcome(_device(), key).json() == {"state": "refused", "problem": refused.json()}
    assert _set_up(device, key).json()["code"] == "request_closed"

    with session_factory() as session:
        failures = select(Throttle.failures).where(Throttle.address == "testclient")
        assert session.scalars(failures).one() == 1

    assert _set_up(device, str(uuid4())).status_code == 200


def test_a_try_that_came_too_early_leaves_its_key_open(
    device: TestClient, session_factory: Factory, key: str
) -> None:
    for _ in range(3):
        _set_up(device, str(uuid4()), code=WRONG_CODE)

    with session_factory() as session:
        waits = select(Throttle.address, Throttle.failures, Throttle.blocked_until)
        before = set(session.execute(waits).all())

    # With the right code: it isn't looked at.
    early = _set_up(device, key)

    assert (early.status_code, early.json()["about_key"]) == (429, False)
    assert int(early.headers["retry-after"]) >= 1

    with session_factory() as session:
        assert set(session.execute(waits).all()) == before

    _stop_waiting(session_factory)

    assert _set_up(device, key).status_code == 200


def test_a_look_up_closes_a_key_that_never_arrived(device: TestClient, key: str) -> None:
    assert _setup_outcome(device, key).json() == {"state": "closed", "problem": None}
    assert _set_up(device, key).json()["code"] == "request_closed"
    assert _setup_outcome(device, key).json()["state"] == "closed"


def test_a_setup_that_still_runs_is_working(
    device: TestClient, session_factory: Factory, key: str
) -> None:
    with unit_of_work(session_factory) as running:
        hold_key(running, key)

        assert _setup_outcome(device, key).json()["state"] == "working"

    assert _setup_outcome(device, key).json()["state"] == "closed"


def test_once_a_password_exists_strangers_store_nothing(
    device: TestClient, session_factory: Factory, key: str
) -> None:
    _set_up(device, str(uuid4()))
    stranger = _device()

    late = _set_up(stranger, key, NEW_PASSWORD)

    assert (late.json()["code"], late.json()["about_key"]) == ("already_set_up", True)
    assert _setup_outcome(stranger, key).json() == {"state": "closed", "problem": None}
    assert _count(session_factory, UnsavedRequest) == 0
    assert _count(session_factory, SetupKey) == 0


def test_a_stranger_learns_nothing_about_other_keys(device: TestClient, key: str) -> None:
    _set_up(device, str(uuid4()))
    refused_key = str(uuid4())
    _change(device, refused_key, WRONG_PASSWORD, NEW_PASSWORD)
    _change(device, key, PASSWORD, NEW_PASSWORD)

    for other_key in (key, refused_key, str(uuid4())):
        assert _setup_outcome(_device(), other_key).json() == {"state": "closed", "problem": None}


def test_a_full_table_forgets_the_oldest_keys_and_still_answers(
    device: TestClient,
    session_factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
    key: str,
) -> None:
    monkeypatch.setattr(setup_keys, "MOST_KEYS", 2)
    oldest, older = str(uuid4()), str(uuid4())

    for stranger_key in (oldest, older):
        _setup_outcome(device, stranger_key)

    refused = _set_up(device, key, code=WRONG_CODE).json()

    assert (refused["code"], refused["about_key"]) == ("wrong_setup_code", True)
    assert _setup_outcome(device, key).json() == {"state": "refused", "problem": refused}

    with session_factory() as session:
        assert set(session.scalars(select(SetupKey.key))) == {older, key}
        assert set(session.scalars(select(UnsavedRequest.key))) == {older, key}

    never_arrived = str(uuid4())
    assert _setup_outcome(device, never_arrived).json()["state"] == "closed"
    assert _set_up(device, never_arrived).json()["code"] == "request_closed"


def test_a_flood_of_keys_hides_no_running_or_finished_setup(
    device: TestClient,
    session_factory: Factory,
    monkeypatch: pytest.MonkeyPatch,
    key: str,
) -> None:
    monkeypatch.setattr(setup_keys, "MOST_KEYS", 2)

    def flood() -> None:
        for _ in range(3):
            assert _setup_outcome(device, str(uuid4())).status_code == 200

    with unit_of_work(session_factory) as running:
        hold_key(running, key)
        flood()

        assert _setup_outcome(device, key).json()["state"] == "working"

    assert _set_up(device, key).status_code == 200
    flood()

    assert _setup_outcome(_device(), key).json()["state"] == "done"


def test_two_requests_that_make_room_do_not_wait_for_each_other(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(setup_keys, "MOST_KEYS", 1)

    with unit_of_work(session_factory) as session:
        setup_keys.look_up_setup(session, "oldest-key")

    with unit_of_work(session_factory) as first, unit_of_work(session_factory) as second:
        second.execute(text("SET LOCAL lock_timeout = '1s'"))
        setup_keys.look_up_setup(first, "first-key")
        first.flush()

        assert setup_keys.look_up_setup(second, "second-key").state == "closed"


def test_setup_keys_are_forgotten_after_a_day(
    device: TestClient, session_factory: Factory, key: str
) -> None:
    _setup_outcome(device, key)
    old_key = str(uuid4())
    _setup_outcome(device, old_key)

    with unit_of_work(session_factory) as session:
        session.execute(
            update(SetupKey)
            .where(SetupKey.key == old_key)
            .values(created_at=utc_now() - timedelta(hours=25))
        )
        # A key of another module is not for this job, however old it is.
        session.add(UnsavedRequest(key="other-module", created_at=utc_now() - timedelta(days=9)))

    jobs.remove_expired(session_factory)

    with session_factory() as session:
        assert set(session.scalars(select(SetupKey.key))) == {key}
        assert set(session.scalars(select(UnsavedRequest.key))) == {key, "other-module"}


def test_a_foreign_site_cannot_close_a_key(
    device: TestClient, session_factory: Factory, key: str
) -> None:
    answer = device.post(
        f"/api/v1/auth/setup/{key}/outcome", headers={"Origin": "https://evil.example"}
    )

    assert answer.status_code == 403
    assert _count(session_factory, UnsavedRequest) == 0


# --- A new password -----------------------------------------------------------------------------


def test_a_changed_password_is_told_after_its_session_ended(device: TestClient, key: str) -> None:
    _set_up(device, str(uuid4()))
    ended_cookie = device.cookies[SESSION_COOKIE]
    ended_token = device.headers["X-CSRF-Token"]
    assert _change(device, key, PASSWORD, NEW_PASSWORD).status_code == 200

    # The answer never reached this tab, so it still has the session that ended.
    tab = _device()
    tab.cookies.set(SESSION_COOKIE, ended_cookie)
    tab.headers["X-CSRF-Token"] = ended_token

    assert _save_outcome(tab, key).status_code == 401

    tab.cookies.clear()
    assert _sign_in(tab, PASSWORD).status_code == 401
    assert _sign_in(tab, NEW_PASSWORD).status_code == 200
    assert _save_outcome(tab, key).json() == {"state": "done", "result": {}, "problem": None}

    # A repeat changes nothing, signs nobody out and gives no new session.
    repeat = _change(tab, key, NEW_PASSWORD, PASSWORD)

    assert (repeat.status_code, repeat.json()["state"]) == (200, "signed_in")
    assert repeat.json()["sessions_ended"] is None
    assert "set-cookie" not in repeat.headers
    assert _device_state(device) == "signed_in"
    assert _sign_in(_device(), NEW_PASSWORD).status_code == 200


def _device_state(client: TestClient) -> str:
    return str(client.get("/api/v1/auth/session").json()["state"])


def test_a_wrong_present_password_is_kept_with_its_key(device: TestClient, key: str) -> None:
    _set_up(device, str(uuid4()))
    refused = _change(device, key, WRONG_PASSWORD, NEW_PASSWORD)

    assert (refused.status_code, refused.json()["about_key"]) == (422, True)
    assert _save_outcome(device, key).json()["problem"] == refused.json()
    assert _change(device, key, PASSWORD, NEW_PASSWORD).json()["code"] == "request_closed"


def test_a_change_that_never_arrived_is_closed(device: TestClient, key: str) -> None:
    _set_up(device, str(uuid4()))

    assert _save_outcome(device, key).json()["state"] == "closed"
    assert _change(device, key, PASSWORD, NEW_PASSWORD).json()["code"] == "request_closed"


# --- Nothing derived from a secret is stored ----------------------------------------------------


def _traces(secrets: dict[str, str]) -> set[str]:
    """Every value as typed and in NFC, and their hashes, also as part of the whole request."""
    typed = set(secrets.values())
    normalised = {name: unicodedata.normalize("NFC", value) for name, value in secrets.items()}
    values = typed | set(normalised.values())
    hashes = {sha256(value.encode()).hexdigest() for value in values}

    return values | hashes | {fingerprint(secrets), fingerprint(normalised)}


def _everything_stored(factory: Factory) -> str:
    with factory() as session:
        rows = [
            row
            for table in Base.metadata.sorted_tables
            for row in session.scalars(text(f'SELECT row_to_json(t)::text FROM "{table.name}" t'))  # noqa: S608
        ]

    return "\n".join(rows)


def test_no_secret_or_its_hash_is_stored_logged_or_told(
    device: TestClient, session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    requests = [
        ("setup", {"setup_token": WRONG_CODE, "password": PASSWORD}),
        ("setup", {"setup_token": SETUP_CODE, "password": "marker-9"}),
        ("setup", {"setup_token": SETUP_CODE, "password": PASSWORD}),
        ("setup", {"setup_token": SETUP_CODE, "password": NEW_PASSWORD}),
        ("sign-in", {"password": WRONG_PASSWORD}),
        ("sign-in", {"password": PASSWORD}),
        ("change-password", {"current_password": WRONG_PASSWORD, "new_password": NEW_PASSWORD}),
        ("change-password", {"current_password": PASSWORD, "new_password": NEW_PASSWORD}),
    ]
    answers = []

    for path, body in requests:
        key = str(uuid4())
        answers += [_post(device, path, body, key), _post(device, path, body, key)]
        answers.append(_setup_outcome(device, key))
        _stop_waiting(session_factory)

    with unit_of_work(session_factory) as session:
        service.reset_password(session)

    # All of it really happened, so there was something to store.
    assert _count(session_factory, IdempotencyRecord) == 2
    # Two refusals, and the key of the password that was too short, closed by its look-up.
    assert _count(session_factory, UnsavedRequest) == 3

    stored = _everything_stored(session_factory)
    told = "\n".join(answer.text for answer in answers)

    for path, body in requests:
        for trace in _traces(body):
            # In JSON an accent can be written as an escape.
            for written in {trace, json.dumps(trace).strip('"')}:
                assert written not in stored, path
                assert written not in caplog.text, path
                assert written not in told, path
