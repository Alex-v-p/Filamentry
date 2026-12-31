"""Rules that need no database: which requests are refused, and how the delay grows."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from filamentry.auth.sessions import MAX_SESSION_AGE
from filamentry.auth.throttle import GLOBAL, delay_after
from filamentry.auth.transport import origin_matches_host
from filamentry.core.settings import get_settings
from filamentry.main import create_app

PUBLIC_PATHS = {
    "/api/v1/auth/session",
    "/api/v1/auth/setup",
    "/api/v1/auth/setup/{key}/outcome",
    "/api/v1/auth/sign-in",
}


def test_the_delay_grows_to_thirty_seconds_and_stays_there() -> None:
    delays = [delay_after(failures).seconds for failures in (1, 2, 3, 4, 5, 6, 7, 8, 500)]

    assert delays == [0, 0, 1, 2, 4, 8, 16, 30, 30]


def test_the_delay_for_all_addresses_starts_later_and_stays_short() -> None:
    delays = [delay_after(failures, GLOBAL).seconds for failures in (20, 21, 22, 23, 24, 500)]

    assert delays == [0, 1, 2, 4, 5, 5]


def test_a_session_ends_after_thirty_days_without_use_and_always_after_180() -> None:
    assert timedelta(seconds=get_settings().session_lifetime_s) == timedelta(days=30)
    assert timedelta(days=180) == MAX_SESSION_AGE


def test_no_route_can_reset_the_password() -> None:
    for path, operations in create_app().openapi()["paths"].items():
        assert "reset" not in path

        for operation in operations.values():
            assert "reset" not in operation["operationId"]


@pytest.mark.parametrize(
    ("origin", "host", "same"),
    [
        ("https://library.example", "library.example", True),
        ("https://library.example", "library.example:443", True),
        ("http://localhost:4600", "localhost:4600", True),
        ("http://localhost:4600", "localhost:8600", False),
        ("https://evil.example", "library.example", False),
        ("null", "library.example", False),
        ("https://library.example:bad", "library.example", False),
    ],
)
def test_origin_must_name_the_host(origin: str, host: str, same: bool) -> None:
    assert origin_matches_host(origin, host) is same


def test_every_data_route_needs_a_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    get_settings.cache_clear()
    app = create_app()
    client = TestClient(app)
    placeholder = "00000000-0000-0000-0000-000000000000"

    for path, operations in app.openapi()["paths"].items():
        if not path.startswith("/api/v1/") or path in PUBLIC_PATHS | {"/api/v1/auth/sign-out"}:
            continue

        url = path
        while "{" in url:
            url = url[: url.index("{")] + placeholder + url[url.index("}") + 1 :]

        for method in operations:
            assert client.request(method, url).status_code == 401, f"{method} {path}"


def test_without_sign_in_a_foreign_origin_is_still_refused() -> None:
    client = TestClient(create_app())

    answer = client.post("/api/v1/auth/sign-out", headers={"Origin": "https://evil.example"})

    assert answer.status_code == 403
    assert client.get("/api/v1/auth/session").json()["state"] == "signed_in"
