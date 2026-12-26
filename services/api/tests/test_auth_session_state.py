"""What the sign-in, setup and password pages are told by ``GET /auth/session``."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.auth import service
from filamentry.auth.https_address import known_https_address
from filamentry.auth.models import SignInSession
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from filamentry.main import create_app
from tests.conftest import SavingClient

Factory = sessionmaker[Session]

PASSWORD = "synthetic-password"
NEW_PASSWORD = "another-synthetic-password"
FIXED_CODE = "synthetic-setup-code"
BACKUP_AT = datetime(2026, 1, 15, 2, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def sign_in_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", "")
    get_settings.cache_clear()


def _device() -> TestClient:
    headers = {"Origin": "https://testserver"}

    return SavingClient(create_app(), base_url="https://testserver", headers=headers)


@pytest.fixture
def device(session_factory: Factory) -> Iterator[TestClient]:
    with _device() as client:
        yield client


def _state(client: TestClient) -> dict[str, Any]:
    state: dict[str, Any] = client.get("/api/v1/auth/session").json()

    return state


def _why_setup(client: TestClient) -> tuple[str, str, str]:
    state = _state(client)

    return state["state"], state["setup_reason"], state["setup_code_kind"]


def _reset(factory: Factory) -> str | None:
    with unit_of_work(factory) as session:
        return service.reset_password(session)


def _choose_password(client: TestClient, code: str | None, password: str = PASSWORD) -> Any:
    answer = client.post("/api/v1/auth/setup", json={"setup_token": code, "password": password})
    client.headers["X-CSRF-Token"] = answer.json().get("csrf_token") or ""

    return answer


def _sign_in(client: TestClient, password: str = PASSWORD) -> Any:
    answer = client.post("/api/v1/auth/sign-in", json={"password": password})
    client.headers["X-CSRF-Token"] = answer.json().get("csrf_token") or ""

    return answer


# --- Which setup --------------------------------------------------------------------------------


@pytest.mark.postgres
def test_a_reset_before_the_first_password_is_still_a_first_setup(
    device: TestClient, session_factory: Factory
) -> None:
    assert _why_setup(device) == ("setup_required", "first", "log")

    code = _reset(session_factory)
    assert _why_setup(device) == ("setup_required", "first", "reset")

    chosen = _choose_password(device, code).json()
    assert (chosen["state"], chosen["setup_reason"], chosen["setup_code_kind"]) == (
        "signed_in",
        None,
        None,
    )


@pytest.mark.postgres
def test_after_a_password_every_reset_is_one_until_a_new_password(
    device: TestClient, session_factory: Factory
) -> None:
    _choose_password(device, _reset(session_factory))
    used_code = _reset(session_factory)
    code = _reset(session_factory)

    assert _why_setup(device) == ("setup_required", "reset", "reset")
    assert _choose_password(device, used_code, NEW_PASSWORD).json()["code"] == "wrong_setup_code"
    assert _choose_password(device, code, NEW_PASSWORD).status_code == 200
    assert _state(device)["setup_reason"] is None


@pytest.mark.postgres
def test_a_fixed_code_is_named_before_and_after_a_reset(
    device: TestClient, session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", FIXED_CODE)
    get_settings.cache_clear()

    assert _why_setup(device) == ("setup_required", "first", "fixed")

    _choose_password(device, FIXED_CODE)

    assert _reset(session_factory) is None
    assert _why_setup(device) == ("setup_required", "reset", "fixed")
    assert _choose_password(device, FIXED_CODE, NEW_PASSWORD).status_code == 200


# --- This session and the others ----------------------------------------------------------------


@pytest.mark.postgres
def test_a_signed_in_device_knows_its_start_and_counts_the_others(
    device: TestClient, session_factory: Factory
) -> None:
    before = utc_now()
    alone = _choose_password(device, _reset(session_factory)).json()

    assert alone["other_sessions"] == 0
    assert before <= datetime.fromisoformat(alone["signed_in_since"]) <= utc_now()

    phone = _device()
    assert _sign_in(phone).json()["other_sessions"] == 1
    assert _state(device)["other_sessions"] == 1
    assert _state(device)["signed_in_since"] == alone["signed_in_since"]

    # An ended session stays stored for a while, but is no device that is signed in.
    with unit_of_work(session_factory) as session:
        phone_only = SignInSession.created_at > datetime.fromisoformat(alone["signed_in_since"])
        session.execute(
            update(SignInSession)
            .where(phone_only)
            .values(expires_at=utc_now() - timedelta(seconds=1))
        )

    assert _state(device)["other_sessions"] == 0
    assert _state(phone)["signed_in_since"] is None
    assert _state(phone)["other_sessions"] is None


@pytest.mark.postgres
def test_a_new_password_tells_how_many_devices_it_signed_out(
    device: TestClient, session_factory: Factory
) -> None:
    _choose_password(device, _reset(session_factory))

    for _ in range(2):
        _sign_in(_device())

    changed = device.post(
        "/api/v1/auth/change-password",
        json={"current_password": PASSWORD, "new_password": NEW_PASSWORD},
    ).json()

    assert (changed["sessions_ended"], changed["other_sessions"]) == (2, 0)
    assert "sessions_ended" not in _state(device)


# --- After a restore ----------------------------------------------------------------------------


@pytest.mark.postgres
def test_a_restore_signs_everybody_out_and_is_told_until_someone_signs_in(
    device: TestClient, session_factory: Factory
) -> None:
    _choose_password(device, _reset(session_factory))
    assert _state(device)["restored_from"] is None

    with unit_of_work(session_factory) as session:
        service.note_restore(session, BACKUP_AT)

    phone = _device()

    for client in (device, phone):
        state = _state(client)
        assert state["state"] == "signed_out"
        assert datetime.fromisoformat(state["restored_from"]) == BACKUP_AT

    assert _sign_in(phone, "wrong-password").status_code == 401
    assert _state(device)["restored_from"] is not None

    assert _sign_in(phone).json()["restored_from"] is None
    assert _state(device)["restored_from"] is None


# --- The https address --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("configured", "told"),
    [
        ("", None),
        ("https://library.example", "https://library.example"),
        (" https://library.example:8443/ ", "https://library.example:8443"),
        ("https://name:secret@library.example/x?y=z", "https://library.example"),
        ("https://[2001:db8::1]:8443", "https://[2001:db8::1]:8443"),
        ("http://library.example", None),
        ("library.example", None),
        ("javascript:alert(1)", None),
        ("https://", None),
        ("https://library.example:port", None),
    ],
)
def test_only_a_real_https_address_is_told(
    monkeypatch: pytest.MonkeyPatch, configured: str, told: str | None
) -> None:
    monkeypatch.setenv("FILAMENTRY_HTTPS_ADDRESS", configured)
    get_settings.cache_clear()

    assert known_https_address() == told


@pytest.mark.postgres
def test_the_https_address_is_told_before_signing_in(
    device: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _state(device)["https_address"] is None

    monkeypatch.setenv("FILAMENTRY_HTTPS_ADDRESS", "https://library.example")
    get_settings.cache_clear()

    assert _state(device)["https_address"] == "https://library.example"
