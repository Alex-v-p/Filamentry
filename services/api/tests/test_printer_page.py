"""What the Printer page is told: which state, with which facts (D6, "What the Printer page shows
per state"; T9 and criteria 1 to 7, 21)."""

from datetime import timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.settings import get_settings
from filamentry.printer.contracts import ConnectionProblem, PrinterStatus
from filamentry.printer.models import Printer
from filamentry.printer.observer import Observation
from tests.test_printer_results_support import Workshop, workshop
from tests.test_printer_support import (
    Bench,
    Others,
    bench,
    look,
    others,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings", "replay_requests", "workshop"]

URL = "/api/v1/printer"


@pytest.fixture
def own_printer(monkeypatch: pytest.MonkeyPatch, bench: Bench, others: Others) -> Bench:
    """The scripted printer is the owner's own."""
    monkeypatch.setenv("FILAMENTRY_CC2_ENABLED", "true")
    get_settings.cache_clear()

    return bench


def _page(client: TestClient) -> dict[str, Any]:
    response = client.get(f"{URL}/page")
    assert response.status_code == 200, response.text
    page: dict[str, Any] = response.json()

    return page


def _confirm(client: TestClient, attempt: dict[str, Any], result: str) -> None:
    response = client.post(
        f"{URL}/attempts/{attempt['id']}/confirm",
        json={"version": attempt["version"], "result": result},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 200, response.text


# --- The recording, step by step ------------------------------------------------------------------


def test_every_step_of_the_recording_gives_its_own_state(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    watcher = Observation()
    seen = []

    for _ in range(13):
        watcher.run(session_factory)
        seen.append(_page(client))

    assert [(page["state"], page["progress_pct"]) for page in seen] == [
        ("idle", None),
        ("printing", 0),
        ("printing", 18),
        ("printing", 24),
        ("printing", 28),
        # Lost contact never means that a print ended, and its last values stand apart.
        ("status_lost", None),
        ("printing", 47),
        ("printing", 48),
        ("status_lost", None),
        ("failed", 51),
        ("printing", 0),
        ("printing", 50),
        ("finished", 100),
    ]

    lost = seen[5]
    assert lost["headline"]["label"] == "Two-tone label"
    assert lost["last_known"] == {
        "received_at": "2026-01-15T17:21:00Z",
        "progress_pct": 28,
        "finish_at": "2026-01-15T18:16:00Z",
        "nozzle_c": 205,
        "bed_c": 75,
        "active_channel": 1,
    }
    assert (seen[8]["last_known"]["progress_pct"], seen[8]["last_known"]["received_at"]) == (
        48,
        "2026-01-15T17:31:30Z",
    )
    assert seen[7]["last_known"] is None

    # Nobody saw the end of the label.
    failed = seen[9]
    assert failed["last_end"] == {
        "earliest_at": "2026-01-15T17:31:30Z",
        "ended_by": "2026-01-15T17:36:00Z",
        "is_seen": False,
    }
    # Its form is on the page, so nothing else waits.
    assert failed["needs_you"] == 0

    finished = seen[12]
    assert finished["headline"]["label"] == "Test clip"
    assert finished["headline"]["elapsed_s"] == 1800
    assert (finished["needs_you"], finished["needs_you_print"]["label"]) == (1, "Two-tone label")


# --- The states -----------------------------------------------------------------------------------


def test_without_a_printer_there_is_nothing_to_show(client: TestClient) -> None:
    page = _page(client)

    assert (page["state"], page["printer"], page["headline"]) == ("no_printer", None, None)


def test_it_connects_until_the_first_status(client: TestClient, own_printer: Bench) -> None:
    assert _page(client)["state"] == "connecting"

    own_printer.see(look(0, None))
    assert _page(client)["state"] == "connecting"


@pytest.mark.parametrize(
    ("status", "state"),
    [
        (PrinterStatus.IDLE, "idle"),
        (PrinterStatus.PREPARING, "preparing"),
        (PrinterStatus.PAUSED, "paused"),
        # A code that the app doesn't know is never read as idle.
        (PrinterStatus.UNKNOWN, "state_unknown"),
        # A failure that was never seen running shows too.
        (PrinterStatus.FAILED, "failed"),
    ],
)
def test_the_state_follows_the_printer(
    client: TestClient, own_printer: Bench, status: PrinterStatus, state: str
) -> None:
    own_printer.see(look(0, status))

    assert _page(client)["state"] == state


def test_a_lost_status_says_so_and_names_a_full_printer(
    client: TestClient, own_printer: Bench
) -> None:
    own_printer.see(look(0, progress=24))
    own_printer.clock_ahead += timedelta(seconds=31)
    lost = _page(client)
    assert (lost["state"], lost["progress_pct"]) == ("status_lost", None)
    assert lost["last_known"]["progress_pct"] == 24

    with own_printer.factory.begin() as session:
        printer = session.scalars(select(Printer)).one()
        printer.last_problem = ConnectionProblem.NO_FREE_CONNECTION

    assert _page(client)["state"] == "no_free_connection"


def test_last_known_ignores_values_that_were_already_unknown(
    client: TestClient, own_printer: Bench
) -> None:
    own_printer.see(look(0, remaining=3600, progress=24))

    with own_printer.factory.begin() as session:
        printer = session.scalars(select(Printer)).one()
        printer.signals = {
            **printer.signals,
            "remaining": {**printer.signals["remaining"], "reported": "unknown"},
            "nozzle": {**printer.signals["nozzle"], "reported": "unknown"},
        }

    own_printer.clock_ahead += timedelta(seconds=31)
    page = _page(client)

    assert page["state"] == "status_lost"
    assert page["last_known"]["progress_pct"] == 24
    assert page["last_known"]["finish_at"] is None
    assert page["last_known"]["nozzle_c"] is None


def test_an_error_code_shows_until_the_printer_stops_sending_it(
    client: TestClient, own_printer: Bench
) -> None:
    own_printer.see(look(0).model_copy(update={"error_code": "0x5A-7"}))
    assert _page(client)["error_code"] == "0x5A-7"

    own_printer.see(look(10))
    assert _page(client)["error_code"] is None


# --- An ended print keeps the headline ------------------------------------------------------------


def test_the_headline_of_an_ended_print_goes_before_a_lost_status(
    client: TestClient, own_printer: Bench
) -> None:
    own_printer.see(look(0, progress=0))
    own_printer.see(look(10, PrinterStatus.CANCELLED, progress=47))
    own_printer.clock_ahead += timedelta(hours=23)
    page = _page(client)

    assert (page["state"], page["progress_pct"]) == ("cancelled", 47)
    assert page["last_known"] is not None

    own_printer.clock_ahead += timedelta(hours=1)
    after_a_day = _page(client)
    assert (after_a_day["state"], after_a_day["headline"]) == ("status_lost", None)
    # It still waits, only not in the headline any more.
    assert after_a_day["needs_you"] == 1


def test_pausing_monitoring_moves_an_unconfirmed_print_out_of_the_headline(
    client: TestClient, own_printer: Bench
) -> None:
    own_printer.see(look(0, progress=0))
    own_printer.see(look(10, PrinterStatus.FINISHED, progress=100))
    before = _page(client)
    print_id = before["headline"]["id"]
    printer_id = before["printer"]["id"]

    response = client.put(
        f"{URL}/printers/{printer_id}/monitoring",
        json={"paused": True},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 200, response.text

    paused = _page(client)
    assert (paused["state"], paused["headline"]) == ("paused_by_owner", None)
    assert (paused["needs_you"], paused["needs_you_print"]["id"]) == (1, print_id)


@pytest.mark.parametrize("result", ["good", "unknown"])
def test_a_confirmed_print_leaves_the_headline(
    client: TestClient, own_printer: Bench, result: str
) -> None:
    own_printer.see(look(0, progress=0))
    own_printer.see(look(10, PrinterStatus.FINISHED, progress=100))
    _confirm(client, _page(client)["headline"], result)
    own_printer.see(look(20, PrinterStatus.IDLE, progress=None))
    page = _page(client)

    assert (page["state"], page["headline"]) == ("idle", None)
    assert page["last_end"]["ended_by"] == "2026-01-15T17:00:10Z"


def test_a_new_print_takes_the_headline(client: TestClient, own_printer: Bench) -> None:
    own_printer.see(look(0, progress=0, job="a", label="First"))
    own_printer.see(look(10, PrinterStatus.FAILED, progress=51, job="a", label="First"))
    own_printer.see(look(20, progress=0, job="b", label="Second"))
    page = _page(client)

    assert (page["state"], page["headline"]["label"]) == ("printing", "Second")
    assert page["needs_you_print"]["label"] == "First"


def test_later_folds_the_form_into_what_still_needs_you(
    client: TestClient, own_printer: Bench
) -> None:
    own_printer.see(look(0, progress=0))
    own_printer.see(look(10, PrinterStatus.FINISHED, progress=100))
    headline = _page(client)["headline"]
    client.put(
        f"{URL}/attempts/{headline['id']}/folded",
        json={"is_folded": True},
        headers={"Idempotency-Key": str(uuid4())},
    )
    page = _page(client)

    assert (page["state"], page["needs_you_print"]["id"]) == ("finished", headline["id"])


# --- Around it ------------------------------------------------------------------------------------


def test_earlier_prints_are_the_last_five_that_are_done(workshop: Workshop) -> None:
    for number in range(1, 7):
        workshop.log(
            name=f"Clip {number}",
            started_at=f"1{number}:00",
            ended_at=f"1{number}:30",
            lines=[workshop.line("Black A", "1")],
        )

    workshop.log(
        name="Open",
        started_at="18:00",
        ended_at="18:30",
        lines=[workshop.line("Black A", "1"), workshop.line("White", None, channel=2)],
    )
    page = _page(workshop.client)

    assert [one["label"] for one in page["earlier"]] == [
        "Clip 6",
        "Clip 5",
        "Clip 4",
        "Clip 3",
        "Clip 2",
    ]
    # The one with an open spool stands in the note above them, with that spool.
    assert page["needs_you_print"]["label"] == "Open"
    assert [one["label"] for one in page["needs_you_spools"]] == ["White"]
