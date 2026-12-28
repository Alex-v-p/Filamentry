import asyncio
import logging
import socket
from io import StringIO

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from sqlalchemy.orm.exc import StaleDataError
from uvicorn.logging import AccessFormatter

from filamentry.core.settings import get_settings
from filamentry.main import create_app


def test_protected_routes_fail_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    get_settings.cache_clear()
    response = TestClient(create_app()).get("/api/v1/system/info")

    assert response.status_code == 401
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["code"] == "not_signed_in"
    assert response.json()["correlation_id"] == response.headers["x-correlation-id"]


def test_health_needs_no_session() -> None:
    assert TestClient(create_app()).get("/health/live").json() == {"status": "ok"}


def test_unknown_routes_use_the_problem_format() -> None:
    response = TestClient(create_app()).get("/api/v1/nothing-here")

    assert response.status_code == 404
    # Never the code of a deleted record.
    assert response.json()["code"] == "unknown_route"


def test_access_logs_omit_query_strings_for_success_and_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = create_app()
    output = StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(AccessFormatter("%(request_line)s %(status_code)s", use_colors=False))
    access = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(access, "handlers", [handler])
    monkeypatch.setattr(access, "propagate", False)

    async def request() -> None:
        config = uvicorn.Config(app, lifespan="off", log_config=None, log_level="info")
        server = uvicorn.Server(config)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            serving = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(5):
                    while not server.started:
                        await asyncio.sleep(0.01)

                    async with httpx.AsyncClient(
                        base_url=f"http://127.0.0.1:{port}", trust_env=False
                    ) as client:
                        ok = await client.get("/health/live", params={"q": "PRIVATE-SUCCESS"})
                        missing = await client.post(
                            "/api/v1/nothing-here", params={"text": "PRIVATE-FAILURE"}
                        )
                    assert (ok.status_code, missing.status_code) == (200, 404)
            finally:
                server.should_exit = True
                await serving

    asyncio.run(request())

    assert output.getvalue().splitlines() == [
        "GET /health/live HTTP/1.1 200 OK",
        "POST /api/v1/nothing-here HTTP/1.1 404 Not Found",
    ]


def test_a_client_cannot_write_text_into_the_correlation_id() -> None:
    response = TestClient(create_app()).get(
        "/health/live", headers={"x-correlation-id": "not a uuid"}
    )

    assert response.headers["x-correlation-id"] != "not a uuid"


@pytest.mark.postgres
def test_ready_checks_the_database(client: TestClient) -> None:
    assert client.get("/health/ready").json() == {"status": "ok"}


def test_an_unexpected_error_can_be_traced() -> None:
    app = create_app()

    @app.get("/broken")
    def broken() -> None:
        raise RuntimeError("secret detail")

    response = TestClient(app, raise_server_exceptions=False).get("/broken")

    assert response.status_code == 500
    assert response.json()["correlation_id"] == response.headers["x-correlation-id"]
    assert "secret detail" not in response.text


def test_simultaneous_edits_are_a_conflict() -> None:
    app = create_app()

    @app.get("/raced")
    def raced() -> None:
        raise StaleDataError

    response = TestClient(app).get("/raced")

    assert (response.status_code, response.json()["code"]) == (409, "changed_elsewhere")


def test_an_empty_setting_is_not_a_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_SETUP_TOKEN", "")
    get_settings.cache_clear()

    assert get_settings().auth_setup_token is None
