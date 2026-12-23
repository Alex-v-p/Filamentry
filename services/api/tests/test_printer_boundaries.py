"""The printer is read-only (A24), every route needs a session (A27), nothing leaks (A29)."""

import logging
import re
from collections.abc import Callable
from uuid import uuid4

import httpx
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.models import ActivityRecord
from filamentry.core.settings import get_settings
from filamentry.main import create_app
from filamentry.printer import attempt_routes, routes
from filamentry.printer.contracts import PrinterObserver
from filamentry.printer.observer import Observation
from tests.test_printer_support import (
    Others,
    others,
    printer_settings,
    replay_requests,
)

__all__ = ["others", "printer_settings", "replay_requests"]

# Each of these changes the app's own records, or whether the app is looking. Adding to this list
# needs the same answer: nothing is sent to a printer.
_CHANGES = {
    ("PUT", "/printers/{printer_id}/monitoring"),
    ("POST", "/attempts"),
    ("POST", "/attempts/accept-estimates"),
    ("PUT", "/attempts/{attempt_id}/match"),
    ("POST", "/attempts/{attempt_id}/match/undo"),
    ("PUT", "/attempts/{attempt_id}/contents"),
    ("POST", "/attempts/{attempt_id}/confirm"),
    ("POST", "/attempts/{attempt_id}/merge"),
    ("PUT", "/uploads/attempts/{attempt_id}/photo"),
}

_CONTROL_WORDS = re.compile(r"start|pause|stop|resume|move|home|heat|gcode|command|print-file")


def _route_table() -> set[tuple[str, str]]:
    return {
        (method, route.path.removeprefix("/printer"))
        for router in (routes.router, attempt_routes.router)
        for route in router.routes
        if isinstance(route, APIRoute)
        for method in route.methods or ()
    }


def _schema_operations() -> set[tuple[str, str]]:
    return {
        (method.upper(), path.removeprefix("/api/v1/printer"))
        for path, operations in create_app().openapi()["paths"].items()
        if path.startswith("/api/v1/printer/")
        for method in operations
    }


@pytest.mark.parametrize("operations", [_route_table, _schema_operations])
def test_no_route_can_tell_a_printer_to_do_anything(
    operations: Callable[[], set[tuple[str, str]]],
) -> None:
    found = operations()

    assert {(method, path) for method, path in found if method != "GET"} == _CHANGES
    assert not any(_CONTROL_WORDS.search(path) for _, path in found)


def test_the_provider_interface_can_only_look() -> None:
    methods = {name for name in vars(PrinterObserver) if not name.startswith("_")}

    assert methods == {"describe", "observe", "fetch_frame", "close"}


def test_every_route_needs_a_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    get_settings.cache_clear()

    with TestClient(create_app(), raise_server_exceptions=False) as client:
        for method, path in _schema_operations():
            url = "/api/v1/printer" + re.sub(r"\{[^}]+\}", str(uuid4()), path)

            assert client.request(method, url).status_code == 401, (method, path)


@pytest.mark.postgres
def test_the_printer_address_shows_up_nowhere(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    loop = Observation()

    for _ in range(13):
        loop.run(session_factory)

    seen = []

    for printer in client.get("/api/v1/printer/printers").json()["items"]:
        base = f"/api/v1/printer/printers/{printer['id']}"
        seen += [client.get(base).text, client.get(f"{base}/observations").text]

    seen.append(client.get("/api/v1/printer/attempts").text)

    with session_factory() as session:
        seen += [f"{row.summary} {row.changes}" for row in session.scalars(select(ActivityRecord))]

    assert replay_requests
    assert "replay.internal" not in " ".join(seen) + caplog.text
