"""The setup code is in the server log once the API has started (docs/design/D9.md)."""

import logging
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.settings import get_settings
from filamentry.main import create_app

PRINTED = re.compile(r"setup code to choose the password: (\S+)")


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
