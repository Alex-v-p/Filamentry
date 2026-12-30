"""The printer is read-only (A24), every route needs a session (A27), nothing leaks (A29)."""

import logging
import re
from collections.abc import Callable
from uuid import uuid4

import httpx
import pytest
from fastapi.routing import iter_route_contexts
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.models import ActivityRecord
from filamentry.core.settings import get_settings
from filamentry.main import create_app
from filamentry.printer.contracts import PrinterObserver
from filamentry.printer.observer import Observation
from tests.test_printer_support import (
    Others,
    others,
    printer_settings,
    replay_requests,
)

__all__ = ["others", "printer_settings", "replay_requests"]

PREFIX = "/api/v1/printer"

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
    # The result form: what the owner says about a print that ended.
    ("POST", "/attempts/draft-form"),
    ("POST", "/attempts/preview"),
    ("POST", "/attempts/{attempt_id}/confirm/preview"),
    # How many pieces of a confirmed print were good: only the app's own counts.
    ("PUT", "/attempts/{attempt_id}/good-pieces"),
    ("PUT", "/attempts/{attempt_id}/folded"),
    ("POST", "/uploads/print-photos"),
    ("DELETE", "/uploads/print-photos/{photo_id}"),
    # One print or two, hiding a logged print, and taking such a change back.
    ("POST", "/attempts/{attempt_id}/not-the-same"),
    ("POST", "/attempts/{attempt_id}/remove"),
    ("POST", "/attempts/{attempt_id}/put-back"),
    ("POST", "/undo"),
    # Moves the time of the app's own next look; nothing is sent.
    ("POST", "/printers/{printer_id}/look-now"),
}

# The Filament pages write down what the owner says about spools and slots. Which spool is in a
# slot is his word about it: nothing of this is sent to a printer, or can load, unload or feed one.
_FILAMENT_CHANGES = {
    # Deletes the app's own record of a used up spool, which is in no slot any more.
    ("DELETE", "/api/v1/filament/spools/{spool_id}"),
    # Quick plan §4.4–5. Apply a stored reading or review a recorded allocation.
    ("POST", "/api/v1/filament/weigh-ins/{weigh_in_id}/apply"),
    ("POST", "/api/v1/filament/slot-reviews/{review_id}/answer"),
    ("POST", "/api/v1/filament/labels/printed"),
    ("PUT", "/api/v1/filament/slots"),
    ("PUT", "/api/v1/filament/slots/colour-answer"),
    ("POST", "/api/v1/filament/slots/late-swap"),
    ("POST", "/api/v1/filament/slots/preview"),
    ("POST", "/api/v1/filament/spools/{spool_id}/use-again"),
    ("POST", "/api/v1/filament/spools/{spool_id}/weigh-ins"),
    ("POST", "/api/v1/filament/spools/{spool_id}/weigh-ins/preview"),
    ("POST", "/api/v1/filament/undo/{event_id}"),
    ("POST", "/api/v1/filament/undo/{event_id}/preview"),
    ("POST", "/api/v1/filament/used-up"),
}

# Queue changes describe requested copies. Recording a run writes a print in this database.
# Finishing a drop accounts for local files and undo archives only new entries.
_QUICK_CHANGES = {
    ("POST", "/api/v1/planner/queue"),
    ("PATCH", "/api/v1/planner/queue/{item_id}"),
    ("POST", "/api/v1/planner/runs/{run_id}/record"),
    ("POST", "/api/v1/imports/drops/{drop_id}/finish"),
    ("POST", "/api/v1/imports/drops/{drop_id}/undo"),
}

# Whole words of a path, so that "remove" is not "move". Longer forms are listed one by one.
_CONTROL_WORDS = re.compile(
    r"(?<![a-z])"
    r"(?:start|restart|pause|unpause|stop|resume|cancel|abort|move|jog|home|homing"
    r"|heat|preheat|heater|heating|gcodes?|commands?|print-files?)"
    r"(?![a-z])"
)

# Changes outside the printer module that may use such a word, each because it cannot reach a
# printer.
_HARMLESS_ELSEWHERE = {
    # Stops the app's own question to its AI.
    ("POST", "/api/v1/ai/runs/{run_id}/cancel"),
    # Stops only the background job for an AI question.
    ("POST", "/api/v1/ai/questions/{run_id}/cancel"),
    # Ends the app's own saving of camera pictures: it changes that row, and the print goes on.
    ("POST", "/api/v1/ai/saved-prints/{saved_print_id}/stop"),
    # Stops asking the AI about stored pictures and throws those scores away. It changes only rows
    # of the trial.
    ("POST", "/api/v1/ai/trial/{trial_id}/run/cancel"),
    # Drops an uploaded file that the library already has.
    ("POST", "/api/v1/imports/records/{record_id}/cancel"),
    # Takes a project off the owner's own planning list. A print that runs goes on.
    ("POST", "/api/v1/planner/items/{project_id}/stop"),
    # Stops the app's own calculation of a plan.
    ("POST", "/api/v1/planner/calculations/{calculation_id}/cancel"),
    # Writes down that a spare piece, which is printed already, counts for another project.
    ("POST", "/api/v1/planner/pieces/move"),
}


def _route_table() -> set[tuple[str, str]]:
    """Every route the app serves, also the ones left out of the schema."""
    return {
        (method, context.path)
        for context in iter_route_contexts(create_app().routes)
        for method in context.methods or ()
        if context.path is not None
    }


def _schema_operations() -> set[tuple[str, str]]:
    return {
        (method.upper(), path)
        for path, operations in create_app().openapi()["paths"].items()
        for method in operations
    }


def _of_printer(operations: set[tuple[str, str]]) -> set[tuple[str, str]]:
    return {
        (method, path.removeprefix(PREFIX))
        for method, path in operations
        if path.startswith(f"{PREFIX}/")
    }


@pytest.mark.parametrize("operations", [_route_table, _schema_operations])
def test_no_route_can_tell_a_printer_to_do_anything(
    operations: Callable[[], set[tuple[str, str]]],
) -> None:
    found = operations()
    own = _of_printer(found)
    elsewhere = {
        (method, path)
        for method, path in found
        if method not in ("GET", "HEAD") and not path.startswith(f"{PREFIX}/")
    }

    assert {(method, path) for method, path in own if method != "GET"} == _CHANGES
    assert {
        (method, path) for method, path in elsewhere if path.startswith("/api/v1/filament")
    } == _FILAMENT_CHANGES
    assert {
        (method, path)
        for method, path in elsewhere
        if path.startswith(("/api/v1/planner/queue", "/api/v1/imports/drops"))
        or (path.startswith("/api/v1/planner/runs/") and path.endswith("/record"))
    } == _QUICK_CHANGES
    assert not any(_CONTROL_WORDS.search(path) for _, path in own)
    assert not {
        (method, path)
        for method, path in elsewhere - _HARMLESS_ELSEWHERE
        if "printer" in path or _CONTROL_WORDS.search(path)
    }


@pytest.mark.parametrize(
    ("path", "is_control"),
    [
        ("/printer/x/move", True),
        ("/printer/x/stop-print", True),
        ("/printer/x/print_start", True),
        ("/printer/restart", True),
        ("/printer/{printer_id}/commands", True),
        ("/library/tags/remove", False),
    ],
)
def test_a_control_word_is_recognised_as_a_whole_word(path: str, is_control: bool) -> None:
    assert bool(_CONTROL_WORDS.search(path)) is is_control


def test_the_provider_interface_can_only_look() -> None:
    methods = {name for name in vars(PrinterObserver) if not name.startswith("_")}

    assert methods == {"describe", "observe", "fetch_frame", "close"}


def test_every_route_needs_a_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FILAMENTRY_AUTH_ENABLED", "true")
    get_settings.cache_clear()

    with TestClient(create_app(), raise_server_exceptions=False) as client:
        for method, path in _of_printer(_schema_operations()):
            url = PREFIX + re.sub(r"\{[^}]+\}", str(uuid4()), path)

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
        seen += [
            client.get(f"{base}{path}").text
            for path in ("", "/observations", "/connection", "/diagnostic-file")
        ]

    seen += [client.get(f"/api/v1/printer/{path}").text for path in ("attempts", "page", "prints")]

    for attempt in client.get("/api/v1/printer/attempts").json()["items"]:
        seen.append(client.get(f"/api/v1/printer/prints/{attempt['id']}").text)
        seen.append(client.get(f"/api/v1/printer/attempts/{attempt['id']}/timeline").text)

    with session_factory() as session:
        seen += [f"{row.summary} {row.changes}" for row in session.scalars(select(ActivityRecord))]

    assert replay_requests
    assert "replay.internal" not in " ".join(seen) + caplog.text
