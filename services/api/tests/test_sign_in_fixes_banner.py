"""The "isn't private" banner: never on the server itself (docs/design/D9.md, "http")."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.settings import get_settings
from filamentry.main import create_app


@pytest.fixture(autouse=True)
def cookie_without_secure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    monkeypatch.setenv("FILAMENTRY_SESSION_COOKIE_SECURE", "false")
    get_settings.cache_clear()


@pytest.mark.parametrize(
    ("address", "is_pointed_out"),
    [
        ("http://localhost:4600", False),
        ("http://127.0.0.1:4600", False),
        ("http://[::1]:4600", False),
        ("http://filamentry.localhost", False),
        ("http://192.168.1.10:4600", True),
        ("http://filamentry.example", True),
    ],
)
def test_the_insecure_cookie_is_only_pointed_out_away_from_the_server_itself(
    session_factory: sessionmaker[Session], address: str, is_pointed_out: bool
) -> None:
    # The host is given as a header: the test client can't take an IPv6 address apart.
    host = address.removeprefix("http://")
    client = TestClient(create_app())

    state = client.get("/api/v1/auth/session", headers={"Host": host}).json()

    assert state["insecure_cookie"] is is_pointed_out
