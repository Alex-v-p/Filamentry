"""Trying again, "Try now", pausing, the connection details and the diagnostic file (D6,
"Connection details"; criteria 16 to 18, A24, A29)."""

import logging
from datetime import datetime, timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from filamentry.activity.contracts import OWNER
from filamentry.activity.models import ActivityRecord
from filamentry.core.clock import local_timezone, utc_now
from filamentry.core.signals import SignalState
from filamentry.printer import diagnostic_file, ingest, observer, service
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import (
    ConnectionProblem,
    ObservedChannel,
    ObservedJob,
    PrinterObservation,
    PrinterStatus,
    ProviderDataError,
)
from filamentry.printer.models import Observation, Printer
from tests.test_printer_support import (
    START,
    Bench,
    Others,
    bench,
    look,
    others,
    picture,
    printer_settings,
    reading,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings"]

URL = "/api/v1/printer/printers"

FULL = look(0, None).model_copy(update={"problem": ConnectionProblem.NO_FREE_CONNECTION})


class Clock:
    """The server's clock, which these tests move by hand."""

    def __init__(self) -> None:
        self.now = utc_now()

    def __call__(self) -> datetime:
        return self.now

    def pass_by(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock(bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch) -> Clock:
    made = Clock()

    for module in (observer, ingest):
        monkeypatch.setattr(module, "utc_now", made)

    return made


def _look_again(bench: Bench) -> None:
    """A round of the worker, without a helper that ends its waits."""
    bench.loop.run(bench.factory)


def _row(bench: Bench) -> Printer:
    with bench.factory() as session:
        return session.scalars(select(Printer)).one()


def _details(client: TestClient) -> dict[str, Any]:
    [printer] = client.get(URL).json()["items"]
    response = client.get(f"{URL}/{printer['id']}/connection")
    assert response.status_code == 200, response.text
    found: dict[str, Any] = response.json()

    return found


def _post(client: TestClient, bench: Bench, action: str) -> Any:
    return client.post(
        f"{URL}/{_row(bench).id}/{action}", headers={"Idempotency-Key": str(uuid4())}
    )


def _pause(client: TestClient, bench: Bench, key: str | None = None, **body: Any) -> Any:
    return client.put(
        f"{URL}/{_row(bench).id}/monitoring",
        json=body,
        headers={"Idempotency-Key": key or str(uuid4())},
    )


def _waits(bench: Bench, clock: Clock, answer: PrinterObservation | Exception, tries: int) -> Any:
    """How long the app waits after each planned try."""
    bench.printer.next_look = answer
    waits = []

    for _ in range(tries):
        _look_again(bench)
        retry_after = _row(bench).retry_after
        assert retry_after is not None
        waits.append(round((retry_after - clock.now).total_seconds()))
        clock.now = retry_after

    return waits


# --- The rhythm of trying again -------------------------------------------------------------------


def test_it_tries_every_half_minute_but_leaves_a_full_printer_alone_longer(
    bench: Bench, clock: Clock
) -> None:
    assert _waits(bench, clock, httpx.ConnectError("no route"), 3) == [30, 30, 30]
    assert _waits(bench, clock, FULL, 5) == [120, 300, 600, 900, 900]
    # Another problem, and after that a full printer again: from the start.
    assert _waits(bench, clock, httpx.ReadTimeout("slow"), 1) == [30]
    assert _waits(bench, clock, FULL, 1) == [120]


def test_try_now_is_one_look_more_and_keeps_the_rhythm(
    client: TestClient, bench: Bench, clock: Clock
) -> None:
    _waits(bench, clock, FULL, 1)
    _look_again(bench)
    planned_at = _row(bench).retry_after
    clock.pass_by(60)

    assert _post(client, bench, "look-now").status_code == 204
    _look_again(bench)
    after = _row(bench)
    assert (after.consecutive_failures, after.retry_after) == (3, planned_at)

    # Once: the next round waits as planned.
    _look_again(bench)
    assert _row(bench).consecutive_failures == 3

    # The rhythm goes on where it was.
    clock.pass_by(240)
    _look_again(bench)
    retry_after = _row(bench).retry_after
    assert retry_after is not None
    assert round((retry_after - clock.now).total_seconds()) == 600


def test_a_look_that_works_ends_the_waiting(client: TestClient, bench: Bench, clock: Clock) -> None:
    _waits(bench, clock, FULL, 2)
    _look_again(bench)
    bench.printer.next_look = look(10)
    _post(client, bench, "look-now")
    _look_again(bench)
    row = _row(bench)

    assert (row.retry_after, row.last_problem, row.consecutive_failures) == (None, None, 0)


# --- Pausing --------------------------------------------------------------------------------------


def test_a_pause_can_last_an_hour_until_the_morning_or_until_it_is_turned_on(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    before = utc_now()

    assert _pause(client, bench, paused=True, length="hour").status_code == 200
    until = _row(bench).paused_until
    assert until is not None and until - before == pytest.approx(
        timedelta(hours=1), abs=timedelta(seconds=30)
    )

    _pause(client, bench, paused=True, length="morning")
    until = _row(bench).paused_until
    assert until is not None
    local = until.astimezone(local_timezone())
    assert (local.hour, local.minute) == (7, 0)
    assert (local.date() - before.astimezone(local_timezone()).date()).days == 1

    _pause(client, bench, paused=True, length="until_on")
    assert _row(bench).paused_until is None and _row(bench).paused


def test_the_same_request_again_does_not_make_the_pause_longer(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    key = str(uuid4())
    _pause(client, bench, key, paused=True, length="hour")
    until = _row(bench).paused_until
    _pause(client, bench, key, paused=True, length="hour")

    assert _row(bench).paused_until == until


def test_a_pause_has_one_end(client: TestClient, bench: Bench, others: Others) -> None:
    bench.see(look(0))
    both = {"length": "hour", "paused_until": "2030-01-01T00:00:00Z"}

    assert _pause(client, bench, paused=True, **both).status_code == 422
    assert _pause(client, bench, paused=False, length="hour").status_code == 422


def test_try_now_never_looks_while_monitoring_is_paused(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    _pause(client, bench, paused=True, length="hour")
    refused = _post(client, bench, "look-now")

    assert (refused.status_code, refused.json()["code"]) == (409, "monitoring_paused")
    assert _details(client)["watching_paused_until"] is not None


def test_a_pause_during_a_look_hangs_up_at_once_and_stores_nothing(
    bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.see(look(0))
    hung_up: list[bool] = []

    def observe() -> PrinterObservation:
        with bench.factory.begin() as session:
            printer_id = session.scalars(select(Printer.id)).one()
            service.set_monitoring(session, OWNER, printer_id, paused=True)

        return look(10)

    monkeypatch.setattr(bench.printer, "observe", observe)
    monkeypatch.setattr(bench.printer, "close", lambda: hung_up.append(True))
    _look_again(bench)

    assert hung_up == [True]
    assert _row(bench).last_observed_at == look(0).observed_at


# --- The details ----------------------------------------------------------------------------------


def test_status_and_camera_stand_apart_with_what_was_lost(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(10), picture(10, "one"))
    bench.see(look(60), None)
    bench.see(httpx.ConnectError("no route"))
    bench.clock_ahead += timedelta(seconds=40)
    found = _details(client)

    assert found["status"] | {"next_try_at": None, "last_answer_at": None} == {
        "usual_every_s": 2,
        "unwatched_every_s": None,
        "last_received_at": "2026-01-15T17:01:00Z",
        "last_answer_at": None,
        # From the second to the third status.
        "lost_today": 1,
        "tries_since": 1,
        "next_try_at": None,
        "unreadable": 0,
        "problem": "no_answer",
    }
    assert found["status"]["next_try_at"] is not None
    assert found["camera"]["last_received_at"] == "2026-01-15T17:00:10Z"
    assert found["camera"]["problem"] == "no_answer"


def test_a_damaged_picture_is_an_answer_but_no_picture(
    client: TestClient, bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.see(look(0))
    bench.see(look(10), picture(10, "one"))

    def damaged() -> None:
        raise ProviderDataError

    monkeypatch.setattr(bench.printer, "fetch_frame", damaged)
    bench.see(look(20))
    bench.see(look(30))
    camera = _details(client)["camera"]

    assert (camera["problem"], camera["unreadable"], camera["tries_since"]) == (
        "damaged_pictures",
        2,
        2,
    )
    assert camera["last_received_at"] == "2026-01-15T17:00:10Z"
    assert camera["last_answer_at"].startswith("2026-01-15T17:00:3")


def test_the_same_picture_again_and_again_is_named(
    client: TestClient, bench: Bench, others: Others
) -> None:
    for seconds in (0, 5, 20, 35):
        bench.see(look(seconds), picture(seconds, "same"))

    assert _details(client)["camera"]["problem"] == "same_picture"


def test_what_the_printer_can_tell(client: TestClient, bench: Bench, others: Others) -> None:
    support = {
        "telemetry": "unverified",
        "temperatures": "unverified",
        "progress": "unverified",
        "channels": "unverified",
        "camera": "unsupported",
        "device_alerts": "unsupported",
    }

    def found() -> dict[str, str]:
        with bench.factory.begin() as session:
            session.scalars(select(Printer)).one().capabilities = support

        seen: dict[str, str] = _details(client)["support"]

        return seen

    bench.see(look(0, progress=None))
    # It never sent a percentage or slots, so nobody knows whether it can.
    assert found() == {
        "telemetry": "supported",
        "temperatures": "supported",
        "progress": "not_tested",
        "channels": "not_tested",
        "camera": "not_supported",
        "device_alerts": "not_supported",
    }

    # An old value counts as unavailable now.
    bench.clock_ahead += timedelta(minutes=5)
    assert found()["telemetry"] == "unavailable_now"

    denied = look(600, None)
    status = reading(None, denied.observed_at, SignalState.PERMISSION_DENIED)
    bench.see(denied.model_copy(update={"status": status}))
    assert found()["telemetry"] == "no_permission"


# --- The diagnostic file and what leaks -----------------------------------------------------------

MARKERS = ("10.0.0.7", "CODE-SECRET", "SERIAL-SECRET", "MODEL-SECRET", "PRINT-SECRET")


def test_no_marker_reaches_an_answer_the_file_the_log_or_the_history(
    client: TestClient, bench: Bench, others: Others, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    leaky = " ".join(MARKERS)
    first = look(0, progress=24)
    said = first.model_copy(
        update={
            # A printer can send anything in the place of a code or a name.
            "raw_status": f"2/{leaky}",
            "error_code": leaky,
            "job": ObservedJob(external_id="SERIAL-SECRET", label="PRINT-SECRET MODEL-SECRET"),
            "channels": reading(
                (ObservedChannel(channel=1, condition="loaded", label="MODEL-SECRET"),),
                first.observed_at,
            ),
            "diagnostics": (leaky,),
        }
    )
    bench.see(said, picture(0, leaky))
    bench.see(look(10, progress=25).model_copy(update={"raw_status": "2/1041"}))
    bench.see(httpx.ConnectError(f"refused by http://{leaky}"))
    response = client.get(f"{URL}/{_row(bench).id}/diagnostic-file")
    text = response.text

    assert response.headers["content-type"].startswith("text/plain")
    assert (
        'filename="filamentry-diagnostics-2026-01-15.txt"'
        in (response.headers["content-disposition"])
    )
    assert "2/1041" in text and "problem: no_answer" in text
    assert "printing" in text

    # The names of prints are the owner's to see on the page; the rest never leaves the worker.
    with bench.factory() as session:
        entries = session.scalars(select(ActivityRecord)).all()
        history = " ".join(f"{row.summary} {row.changes}" for row in entries)

    for marker in MARKERS:
        assert marker not in text
        assert marker not in caplog.text

    for marker in MARKERS[:3]:
        assert marker not in history


def test_the_file_covers_a_day_and_stays_small(
    client: TestClient, bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.see(look(0, progress=11.5))
    bench.see(look(25 * 3600, progress=22.5))
    bench.see(look(25 * 3600 + 10, progress=33.5))
    url = f"{URL}/{_row(bench).id}/diagnostic-file"
    text = client.get(url).text
    assert "33.5" in text and "22.5" in text and "11.5" not in text

    monkeypatch.setattr(diagnostic_file, "_MAX_BYTES", len(text.encode()) - 10)
    # The newest reports stay.
    shorter = client.get(url).text
    assert "33.5" in shorter and "22.5" not in shorter


def test_statuses_of_the_last_day_are_kept_however_many_there_are(
    bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FILAMENTRY_PRINTER_HISTORY_LIMIT", "2")
    get_printer_settings.cache_clear()
    hour = 3600

    def kept() -> list[int]:
        with bench.factory() as session:
            moments = session.scalars(
                select(Observation.observed_at).order_by(Observation.observed_at)
            )

            return [round((at - START).total_seconds() / hour) for at in moments]

    for hours in (0, 10, 20, 30):
        bench.see(look(hours * hour))

    assert kept() == [10, 20, 30]

    # Of a printer that says little, the newest ones stay.
    bench.see(look(100 * hour))
    assert kept() == [30, 100]


def test_reading_the_details_changes_nothing(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0, PrinterStatus.PAUSED))
    before = _row(bench)
    _details(client)

    with bench.factory() as session:
        after = service.get_printer(session, before.id)

    assert (after.retry_after, after.look_now_at) == (before.retry_after, before.look_now_at)
