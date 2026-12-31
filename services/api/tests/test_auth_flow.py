"""Setup, sign-in, sessions and revocation over HTTP (A27, A28, A29, T12)."""

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.models import ActivityRecord
from filamentry.auth import jobs, reset, secrets_hashing, service, sessions, throttle
from filamentry.auth.dependencies import SESSION_COOKIE
from filamentry.auth.models import Credential, SignInSession, Throttle
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from filamentry.main import create_app
from tests.conftest import SavingClient

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]

PASSWORD = "synthetic-password"
NEW_PASSWORD = "another-synthetic-password"
SETUP_CODE = "synthetic-setup-code"
ORIGIN = {"Origin": "https://testserver"}


@pytest.fixture(autouse=True)
def sign_in_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", SETUP_CODE)
    get_settings.cache_clear()


def _device() -> TestClient:
    return SavingClient(create_app(), base_url="https://testserver", headers=ORIGIN)


@pytest.fixture
def device(session_factory: Factory) -> Iterator[TestClient]:
    with _device() as client:
        yield client


def _set_up(client: TestClient) -> None:
    answer = client.post(
        "/api/v1/auth/setup", json={"setup_token": SETUP_CODE, "password": PASSWORD}
    )
    assert answer.status_code == 200
    client.headers["X-CSRF-Token"] = answer.json()["csrf_token"]


def _sign_in(client: TestClient, password: str = PASSWORD) -> Any:
    answer = client.post("/api/v1/auth/sign-in", json={"password": password})

    if answer.status_code == 200:
        client.headers["X-CSRF-Token"] = answer.json()["csrf_token"]

    return answer


def _state(client: TestClient) -> str:
    return str(client.get("/api/v1/auth/session").json()["state"])


def _actions(factory: Factory) -> list[str]:
    with factory() as session:
        return list(
            session.scalars(select(ActivityRecord.action).order_by(ActivityRecord.occurred_at))
        )


@contextmanager
def _no_time_passes() -> Iterator[None]:
    """The first delay is one second, which a busy machine can need for a single request."""
    now = utc_now()

    with pytest.MonkeyPatch.context() as patched:
        patched.setattr(throttle, "utc_now", lambda: now)
        yield


def _stop_waiting(factory: Factory) -> None:
    with unit_of_work(factory) as session:
        session.execute(update(Throttle).values(blocked_until=utc_now()))


def test_setup_signs_in_once(device: TestClient, session_factory: Factory) -> None:
    assert _state(device) == "setup_required"

    _set_up(device)

    assert _state(device) == "signed_in"
    assert device.get("/api/v1/system/info").status_code == 200

    again = _device().post(
        "/api/v1/auth/setup", json={"setup_token": SETUP_CODE, "password": NEW_PASSWORD}
    )

    assert again.status_code == 409
    assert _actions(session_factory) == ["auth.password_set", "auth.signed_in"]


def test_the_cookie_is_protected_and_only_hashes_are_stored(
    device: TestClient, session_factory: Factory
) -> None:
    answer = device.post(
        "/api/v1/auth/setup", json={"setup_token": SETUP_CODE, "password": PASSWORD}
    )
    cookie = answer.headers["set-cookie"].lower()

    assert {"httponly", "samesite=strict", "secure"} <= {part.strip() for part in cookie.split(";")}

    with session_factory() as session:
        stored_hash = session.scalars(select(Credential.password_hash)).one()
        token_hash = session.scalars(select(SignInSession.token_hash)).one()

    assert stored_hash is not None
    assert stored_hash.startswith("$argon2id$")
    assert token_hash != device.cookies[SESSION_COOKIE]


def test_a_generated_setup_code_is_logged_once_and_survives_restarts(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", "")
    get_settings.cache_clear()
    logged: list[str] = []
    monkeypatch.setattr(
        "filamentry.auth.routes.logger.warning", lambda _, code: logged.append(code)
    )

    assert _state(_device()) == "setup_required"
    assert _state(_device()) == "setup_required"
    assert len(logged) == 1

    answer = _device().post(
        "/api/v1/auth/setup", json={"setup_token": logged[0], "password": PASSWORD}
    )

    assert answer.status_code == 200


def test_racing_setups_have_one_winner(session_factory: Factory) -> None:
    first = session_factory()
    service.set_up(first, SETUP_CODE, PASSWORD, "10.0.0.1")
    outcomes: list[Any] = []

    def second_setup() -> None:
        with unit_of_work(session_factory) as session:
            outcomes.append(service.set_up(session, SETUP_CODE, NEW_PASSWORD, "10.0.0.2"))

    racer = threading.Thread(target=second_setup)
    racer.start()
    racer.join(timeout=0.5)

    # Still waiting for the first transaction, which holds the credential row.
    assert racer.is_alive()

    first.commit()
    first.close()
    racer.join(timeout=10)

    assert outcomes[0].error.code == "already_set_up"


def test_without_a_session_data_is_refused(device: TestClient) -> None:
    _set_up(device)

    assert _device().get("/api/v1/activity").status_code == 401

    stranger = _device()
    stranger.cookies.set(SESSION_COOKIE, "made-up")

    assert stranger.get("/api/v1/activity").status_code == 401


@pytest.mark.parametrize(
    ("headers", "code"),
    [
        ({"Origin": "https://evil.example"}, "cross_origin"),
        ({"Origin": "null"}, "cross_origin"),
        ({"X-CSRF-Token": "wrong"}, "csrf_failed"),
        ({"X-CSRF-Token": ""}, "csrf_failed"),
        # An empty Origin here means: send the request without that header.
        ({"Origin": ""}, "cross_origin"),
        ({"Origin": "", "Sec-Fetch-Site": "cross-site"}, "cross_origin"),
    ],
)
def test_a_change_needs_the_own_origin_and_csrf_token(
    device: TestClient, headers: dict[str, str], code: str
) -> None:
    _set_up(device)

    if headers.get("Origin") == "":
        del device.headers["Origin"]
        headers = {name: value for name, value in headers.items() if name != "Origin"}

    answer = device.post("/api/v1/auth/sign-out-everywhere", headers=headers)

    assert answer.status_code == 403
    assert answer.json()["code"] == code
    assert _state(device) == "signed_in"


def test_a_foreign_site_cannot_try_passwords(device: TestClient) -> None:
    _set_up(device)

    answer = _device().post(
        "/api/v1/auth/sign-in",
        json={"password": PASSWORD},
        headers={"Origin": "https://evil.example"},
    )

    assert answer.status_code == 403


def test_wrong_passwords_slow_down_but_never_lock_out(
    device: TestClient, session_factory: Factory
) -> None:
    _set_up(device)
    other = _device()

    with _no_time_passes():
        for _ in range(3):
            assert _sign_in(other, "wrong-password").status_code == 401

        early = _sign_in(other)

    assert early.status_code == 429
    assert int(early.headers["retry-after"]) >= 1
    # The signed-in device carries on.
    assert device.get("/api/v1/activity").status_code == 200

    _stop_waiting(session_factory)

    assert _sign_in(other).status_code == 200


def _device_at(address: str) -> TestClient:
    return TestClient(
        create_app(), base_url="https://testserver", headers=ORIGIN, client=(address, 4000)
    )


def test_the_delay_is_kept_per_address_and_cannot_be_spoofed(device: TestClient) -> None:
    _set_up(device)
    attacker = _device_at("192.168.1.66")

    with _no_time_passes():
        for _ in range(3):
            _sign_in(attacker, "wrong-password")

        spoofed = attacker.post(
            "/api/v1/auth/sign-in",
            json={"password": PASSWORD},
            headers={"X-Forwarded-For": "10.1.1.1"},
        )

    assert spoofed.status_code == 429
    assert _sign_in(_device_at("192.168.1.20")).status_code == 200


def test_guesses_from_many_addresses_are_slowed_without_a_lockout(
    device: TestClient, session_factory: Factory
) -> None:
    _set_up(device)

    with _no_time_passes():
        for index in range(21):
            guess = _sign_in(_device_at(f"10.0.0.{index}"), "wrong-password")
            assert guess.status_code == 401

        stranger = _sign_in(_device_at("10.0.1.1"))

    assert stranger.status_code == 429
    assert int(stranger.headers["retry-after"]) <= 5
    assert device.get("/api/v1/activity").status_code == 200

    _stop_waiting(session_factory)

    assert _sign_in(_device_at("10.0.1.1")).status_code == 200


def test_sign_out_is_repeatable(device: TestClient, session_factory: Factory) -> None:
    _set_up(device)

    assert device.post("/api/v1/auth/sign-out").json()["state"] == "signed_out"
    assert device.post("/api/v1/auth/sign-out").json()["state"] == "signed_out"
    assert device.get("/api/v1/activity").status_code == 401
    assert _actions(session_factory).count("auth.signed_out") == 1


def test_sign_out_everywhere_ends_the_other_device(device: TestClient) -> None:
    _set_up(device)
    phone = _device()
    _sign_in(phone)

    assert device.post("/api/v1/auth/sign-out-everywhere").status_code == 200
    assert _state(phone) == "signed_out"


def test_changing_the_password_signs_out_the_other_device(device: TestClient) -> None:
    _set_up(device)
    phone = _device()
    _sign_in(phone)

    refused = device.post(
        "/api/v1/auth/change-password",
        json={"current_password": "wrong-password", "new_password": NEW_PASSWORD},
    )

    assert refused.status_code == 422
    assert _state(phone) == "signed_in"

    changed = device.post(
        "/api/v1/auth/change-password",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    )

    assert changed.status_code == 200
    assert _state(device) == "signed_in"
    assert _state(phone) == "signed_out"
    assert _sign_in(phone).status_code == 401
    assert _sign_in(phone, NEW_PASSWORD).status_code == 200


@pytest.mark.parametrize("password", ["short", "x" * 201])
def test_password_length_is_limited(device: TestClient, password: str) -> None:
    answer = device.post(
        "/api/v1/auth/setup", json={"setup_token": SETUP_CODE, "password": password}
    )

    assert answer.status_code == 422
    assert password not in answer.text


def test_secrets_stay_out_of_logs_and_history(
    device: TestClient, session_factory: Factory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG", logger="filamentry")
    _set_up(device)
    _sign_in(_device(), "wrong-password")

    history = device.get("/api/v1/activity").text
    cookie = device.cookies[SESSION_COOKIE]

    for secret in (PASSWORD, "wrong-password", SETUP_CODE, cookie):
        assert secret not in history
        assert secret not in caplog.text


def test_plain_http_is_explained_instead_of_looping(session_factory: Factory) -> None:
    lan = TestClient(
        create_app(),
        base_url="http://192.0.2.10:4600",
        headers={"Origin": "http://192.0.2.10:4600"},
    )

    assert lan.get("/api/v1/auth/session").json()["insecure_transport"] is True
    assert _sign_in(lan).json()["code"] == "insecure_transport"


def test_an_old_hash_is_upgraded_at_sign_in(
    device: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        secrets_hashing, "password_hasher", PasswordHasher(time_cost=1, memory_cost=1024)
    )
    _set_up(device)
    monkeypatch.setattr(
        secrets_hashing, "password_hasher", PasswordHasher(time_cost=2, memory_cost=1024)
    )

    assert _sign_in(device).status_code == 200

    with session_factory() as session:
        upgraded = session.scalars(select(Credential.password_hash)).one()

    assert upgraded is not None
    assert "t=2" in upgraded


def test_an_idle_session_ends_and_is_cleaned_up(
    device: TestClient, session_factory: Factory
) -> None:
    _set_up(device)

    with unit_of_work(session_factory) as session:
        session.execute(update(SignInSession).values(expires_at=utc_now() - timedelta(seconds=1)))

    assert _state(device) == "signed_out"
    assert device.get("/api/v1/activity").status_code == 401

    jobs.remove_expired(session_factory)

    with session_factory() as session:
        assert session.scalars(select(SignInSession)).all() == []


def test_use_renews_an_idle_session(device: TestClient, session_factory: Factory) -> None:
    _set_up(device)
    soon = utc_now() + timedelta(minutes=5)

    with unit_of_work(session_factory) as session:
        session.execute(
            update(SignInSession).values(
                expires_at=soon, last_seen_at=utc_now() - timedelta(days=1)
            )
        )

    assert device.get("/api/v1/activity").status_code == 200

    with session_factory() as session:
        assert session.scalars(select(SignInSession.expires_at)).one() > soon


def test_renewal_stops_at_the_maximum_age(device: TestClient, session_factory: Factory) -> None:
    _set_up(device)
    created_at = utc_now() - sessions.MAX_SESSION_AGE + timedelta(days=1)

    with unit_of_work(session_factory) as session:
        session.execute(
            update(SignInSession).values(
                created_at=created_at, last_seen_at=utc_now() - timedelta(days=1)
            )
        )

    assert device.get("/api/v1/activity").status_code == 200

    with session_factory() as session:
        expires_at = session.scalars(select(SignInSession.expires_at)).one()

    assert expires_at == created_at + sessions.MAX_SESSION_AGE


def test_a_cookie_without_secure_is_pointed_out(
    device: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert device.get("/api/v1/auth/session").json()["insecure_cookie"] is False

    monkeypatch.setenv("FILAMENTRY_SESSION_COOKIE_SECURE", "false")
    get_settings.cache_clear()

    assert device.get("/api/v1/auth/session").json()["insecure_cookie"] is True


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("sign-in", {"password": "\ud800abcdefghij"}),
        ("setup", {"setup_token": "\ud800", "password": PASSWORD}),
        ("setup", {"setup_token": SETUP_CODE, "password": "\ud800abcdefghij"}),
    ],
)
def test_text_that_cannot_be_encoded_is_refused(
    device: TestClient, path: str, body: dict[str, str]
) -> None:
    # json.dumps writes the lone surrogate as an escape, as a hostile client would.
    answer = device.post(
        f"/api/v1/auth/{path}",
        content=json.dumps(body),
        headers={"Content-Type": "application/json"},
    )

    assert answer.status_code == 422
    assert "abcdefghij" not in answer.text


def test_the_reset_command_ends_everything(
    device: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _set_up(device)
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", "")
    get_settings.cache_clear()

    reset.main()
    code = capsys.readouterr().out.strip().rsplit(" ", 1)[-1]

    assert _state(device) == "setup_required"
    assert device.get("/api/v1/activity").status_code == 401

    answer = device.post("/api/v1/auth/setup", json={"setup_token": code, "password": NEW_PASSWORD})

    assert answer.status_code == 200
