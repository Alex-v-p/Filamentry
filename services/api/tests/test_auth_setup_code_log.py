"""The setup code is in the server log once the API has started (docs/design/D9.md)."""

import logging
import re
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.auth import service
from filamentry.core.database import unit_of_work
from filamentry.core.settings import get_settings
from filamentry.main import create_app
from tests.conftest import SavingClient

PRINTED = re.compile(r"setup code to choose the password: (\S+)")

FIXED_CODE = "synthetic-fixed-setup-code"
PASSWORD = "synthetic test password"


@pytest.fixture(autouse=True)
def sign_in_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", "")
    get_settings.cache_clear()


@pytest.fixture
def log(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> pytest.LogCaptureFixture:
    # The app would take over the root logger, and with it the capture.
    monkeypatch.setattr("filamentry.main.configure_logging", lambda: None)
    caplog.set_level(logging.WARNING, logger="filamentry")

    return caplog


def _start() -> None:
    with TestClient(create_app()):
        pass


def test_the_code_is_printed_once_when_the_api_starts(
    session_factory: sessionmaker[Session], log: pytest.LogCaptureFixture
) -> None:
    _start()

    assert len(PRINTED.findall(log.text)) == 1

    # A restart keeps the code and doesn't print it again.
    _start()

    assert len(PRINTED.findall(log.text)) == 1


def _fix_the_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", FIXED_CODE)
    get_settings.cache_clear()


def _store_a_password(monkeypatch: pytest.MonkeyPatch) -> None:
    _fix_the_code(monkeypatch)

    headers = {"Origin": "https://testserver"}

    with SavingClient(create_app(), base_url="https://testserver", headers=headers) as client:
        body = {"setup_token": FIXED_CODE, "password": PASSWORD}
        answer = client.post("/api/v1/auth/setup", json=body)
        assert answer.status_code == 200, answer.text

    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", "")
    get_settings.cache_clear()


def _reset_the_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """As the reset command does: it prints the new code itself."""
    _store_a_password(monkeypatch)

    with unit_of_work() as session:
        assert service.reset_password(session)


@pytest.mark.parametrize("prepare", [_fix_the_code, _store_a_password, _reset_the_database])
def test_no_code_is_printed_when_the_start_creates_none(
    session_factory: sessionmaker[Session],
    log: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    prepare: Callable[[pytest.MonkeyPatch], None],
) -> None:
    prepare(monkeypatch)
    log.clear()

    _start()

    assert not PRINTED.findall(log.text)
    assert FIXED_CODE not in log.text


def test_nothing_is_printed_with_sign_in_turned_off(
    session_factory: sessionmaker[Session],
    log: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "false")
    get_settings.cache_clear()

    _start()

    assert not PRINTED.findall(log.text)


def test_the_api_starts_without_its_database(
    monkeypatch: pytest.MonkeyPatch, log: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv(
        "FILAMENTRY_DATABASE_URL", "postgresql+psycopg://test:synthetic@localhost:1/test"
    )
    get_settings.cache_clear()

    with TestClient(create_app()) as client:
        assert client.get("/health/live").status_code == 200

    # A forgotten password can't wait for the next start, so the warning names the way out.
    assert "filamentry.auth.reset" in log.text
