"""What counts as the same password, and how long it is (D9 criterion 2)."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.auth.passwords import RAW_MAX_LENGTH
from filamentry.auth.secrets_hashing import hash_password, password_matches
from filamentry.core.settings import get_settings
from filamentry.main import create_app
from tests.conftest import SavingClient

SETUP_CODE = "synthetic-setup-code"

ONE_CODEPOINT = "caf\u00e9-synthetic"
WITH_AN_ACCENT = "cafe\u0301-synthetic"
# One picture on the screen, five codepoints.
FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"


@pytest.fixture
def device(
    session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", SETUP_CODE)
    get_settings.cache_clear()
    headers = {"Origin": "https://testserver"}

    with SavingClient(create_app(), base_url="https://testserver", headers=headers) as client:
        yield client


def _set_up(client: TestClient, password: str, code: str = SETUP_CODE) -> Any:
    answer = client.post("/api/v1/auth/setup", json={"setup_token": code, "password": password})

    if answer.status_code == 200:
        client.headers["X-CSRF-Token"] = answer.json()["csrf_token"]

    return answer.status_code


def _sign_in(client: TestClient, password: str) -> Any:
    return client.post("/api/v1/auth/sign-in", json={"password": password}).status_code


def test_hashing_and_comparing_use_the_same_form() -> None:
    assert password_matches(hash_password(WITH_AN_ACCENT), ONE_CODEPOINT)
    assert password_matches(hash_password(ONE_CODEPOINT), WITH_AN_ACCENT)
    assert not password_matches(hash_password(ONE_CODEPOINT), "cafe-synthetic")


@pytest.mark.postgres
def test_an_accent_typed_on_another_device_is_the_same_password(device: TestClient) -> None:
    assert _set_up(device, ONE_CODEPOINT) == 200
    assert _sign_in(device, WITH_AN_ACCENT) == 200

    change = {"current_password": WITH_AN_ACCENT, "new_password": f"new-{WITH_AN_ACCENT}"}
    device.headers["X-CSRF-Token"] = device.get("/api/v1/auth/session").json()["csrf_token"]

    assert device.post("/api/v1/auth/change-password", json=change).status_code == 200
    assert _sign_in(device, f"new-{ONE_CODEPOINT}") == 200


@pytest.mark.postgres
@pytest.mark.parametrize(
    ("password", "status"),
    [
        ("x" * 9, 422),
        ("x" * 10, 200),
        ("x" * 200, 200),
        ("x" * 201, 422),
        # Ten codepoints as typed, nine once the accent joined its letter.
        ("e\u0301" + "x" * 8, 422),
        ("e\u0301" * 200, 200),
        ("e\u0301" * 201, 422),
        (FAMILY * 2, 200),
        ("x" * (RAW_MAX_LENGTH + 1), 422),
        (" " * 10, 200),
    ],
)
def test_the_length_is_counted_in_codepoints_after_normalising(
    device: TestClient, password: str, status: int
) -> None:
    assert _set_up(device, password) == status


@pytest.mark.postgres
def test_a_long_password_is_told_its_length_and_not_repeated(device: TestClient) -> None:
    answer = device.post(
        "/api/v1/auth/setup", json={"setup_token": SETUP_CODE, "password": "x" * 212}
    )

    assert "212" in answer.json()["errors"][0]["message"]
    assert "xxx" not in answer.text


@pytest.mark.postgres
def test_spaces_around_a_setup_code_are_ignored_and_capitals_count(device: TestClient) -> None:
    assert _set_up(device, ONE_CODEPOINT, SETUP_CODE.upper()) == 422
    assert _set_up(device, ONE_CODEPOINT, f"  {SETUP_CODE}\n") == 200


@pytest.mark.postgres
def test_an_absurdly_long_setup_code_is_refused_and_not_repeated(device: TestClient) -> None:
    too_long = "marker" + "c" * RAW_MAX_LENGTH
    body = {"setup_token": too_long, "password": ONE_CODEPOINT}

    answer = device.post("/api/v1/auth/setup", json=body)

    assert answer.status_code == 422
    assert answer.json()["errors"][0]["field"] == "setup_token"
    assert "marker" not in answer.text
    assert "ccc" not in answer.text


@pytest.mark.postgres
def test_a_fixed_code_can_be_longer_than_a_password(
    device: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", "c" * 300)
    get_settings.cache_clear()

    assert _set_up(device, ONE_CODEPOINT, "c" * 300) == 200
