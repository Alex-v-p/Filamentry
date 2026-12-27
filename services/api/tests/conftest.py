"""Shared fixtures. PostgreSQL tests get their own migrated database, emptied for every test."""

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from httpx import Headers
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import Session, sessionmaker

from filamentry.auth.transport import SAFE_METHODS
from filamentry.core import database
from filamentry.core.settings import get_settings
from filamentry.main import create_app

API_ROOT = Path(__file__).resolve().parents[1]
HANDOVER_FIXTURES = API_ROOT.parents[1] / "docs" / "handover" / "fixtures"


def _forget_cached_settings() -> None:
    get_settings.cache_clear()
    database.get_engine.cache_clear()
    database.get_lock_engine.cache_clear()
    database.get_session_factory.cache_clear()


@pytest.fixture(autouse=True)
def settings_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Every test runs on temporary folders, without sign-in, printer or AI."""
    monkeypatch.setenv("FILAMENTRY_ENVIRONMENT", "test")
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "false")

    for name in ("originals", "derived", "cache", "pictures", "watched", "backups"):
        folder = tmp_path / name
        folder.mkdir()
        monkeypatch.setenv(f"FILAMENTRY_{name.upper()}_DIR", str(folder))

    _forget_cached_settings()
    yield
    _forget_cached_settings()


@pytest.fixture(scope="session")
def migrated_database_url() -> Iterator[str]:
    server_url = os.environ.get("FILAMENTRY_TEST_DATABASE_URL")

    if not server_url:
        pytest.skip("FILAMENTRY_TEST_DATABASE_URL is not set")

    name = f"filamentry_test_{uuid4().hex[:12]}"
    server = create_engine(server_url, isolation_level="AUTOCOMMIT")

    with server.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))

    url = make_url(server_url).set(database=name).render_as_string(hide_password=False)

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("ALEMBIC_DATABASE_URL", url)
        command.upgrade(Config(str(API_ROOT / "alembic.ini")), "head")

    yield url

    with server.connect() as connection:
        connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    server.dispose()


@pytest.fixture
def session_factory(
    migrated_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[sessionmaker[Session]]:
    """The application's own session factory, on an empty database."""
    monkeypatch.setenv("FILAMENTRY_DATABASE_URL", migrated_database_url)
    _forget_cached_settings()
    engine = database.get_engine()
    tables = ", ".join(f'"{table.name}"' for table in database.Base.metadata.sorted_tables)

    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))

    yield database.get_session_factory()
    engine.dispose()


@pytest.fixture
def session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """One open transaction, rolled back at the end unless the test commits."""
    with session_factory() as open_session:
        yield open_session


class SavingClient(TestClient):
    """Sends a new ``Idempotency-Key`` with every change, as the web app does.

    A test about repeats, or about the key itself, gives its own.
    """

    def request(self, method: str, url: Any, **options: Any) -> Any:
        if method.upper() not in SAFE_METHODS:
            headers = Headers(options.get("headers"))
            headers.setdefault("Idempotency-Key", str(uuid4()))
            options["headers"] = headers

        return super().request(method, url, **options)


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    """The HTTP app on the test database, with sign-in turned off."""
    with SavingClient(create_app(), raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def handover_fixtures() -> Path:
    return HANDOVER_FIXTURES
