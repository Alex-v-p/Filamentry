"""How a print ended: what the owner notes reaches the alerts, and an end nobody saw is a range."""

from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.alerts.contracts import AlertCategory
from filamentry.printer import print_times
from filamentry.printer.contracts import PrinterStatus
from filamentry.printer.observer import Observation
from tests.test_printer_fixes_support import ATTEMPTS, confirm, log_print
from tests.test_printer_support import (
    Bench,
    Others,
    bench,
    incidents_of,
    look,
    others,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings", "replay_requests"]

ALERTS = "/api/v1/alerts"


def _newest(client: TestClient) -> dict[str, Any]:
    attempt: dict[str, Any] = client.get(ATTEMPTS).json()["items"][0]

    return attempt


def _pause(bench: Bench) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.PAUSED))


def test_i268_a_paused_printer_asks_for_attention_until_it_goes_on_or_ends(
    client: TestClient, bench: Bench, others: Others
) -> None:
    _pause(bench)
    [waiting] = client.get(ALERTS).json()["items"]
    assert (waiting["category"], waiting["attempt_id"]) == (
        AlertCategory.NEEDS_ATTENTION,
        _newest(client)["id"],
    )

    # Only the printer knows that a print it still shows has ended.
    assert confirm(client, _newest(client), result="cancelled").status_code == 409
    bench.see(look(20, PrinterStatus.CANCELLED))
    [paused] = incidents_of(bench.factory, AlertCategory.NEEDS_ATTENTION)
    assert paused.resolved_at is not None


def test_confirming_a_failed_print_handles_its_alert_once(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.FAILED))
    [before] = incidents_of(bench.factory, AlertCategory.PRINTER_FAILURE)

    first = confirm(client, _newest(client), outcome="failed").json()
    [handled] = incidents_of(bench.factory, AlertCategory.PRINTER_FAILURE)
    confirm(client, first, outcome="failed")
    [repeated] = incidents_of(bench.factory, AlertCategory.PRINTER_FAILURE)

    assert before.handled_at is None
    assert handled.handled_at is not None
    assert repeated.handled_at == handled.handled_at


def _undo(client: TestClient, undo_id: str) -> None:
    answer = client.post(
        "/api/v1/printer/undo", json={"undo_id": undo_id}, headers={"Idempotency-Key": str(uuid4())}
    )
    assert answer.status_code == 200, answer.text


def test_undoing_the_result_puts_the_alert_back_with_its_dot(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(10, PrinterStatus.FAILED))
    noted = confirm(client, _newest(client), outcome="failed").json()
    corrected = confirm(client, noted, outcome="succeeded").json()

    # Only another result: it stays noted.
    _undo(client, corrected["undo_id"])
    [handled] = incidents_of(bench.factory, AlertCategory.PRINTER_FAILURE)
    assert handled.handled_at is not None and handled.result_noted_at is not None

    _undo(client, noted["undo_id"])
    [back] = incidents_of(bench.factory, AlertCategory.PRINTER_FAILURE)
    assert (back.handled_at, back.result_noted_at) == (None, None)


def test_a_refused_answer_leaves_the_alert_open(
    client: TestClient, bench: Bench, others: Others
) -> None:
    _pause(bench)

    assert confirm(client, _newest(client)).json()["code"] == "still_running"

    [paused] = incidents_of(bench.factory, AlertCategory.NEEDS_ATTENTION)
    assert paused.resolved_at is None


def test_a_note_alone_leaves_the_question_how_it_went_open(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(300, PrinterStatus.IDLE))
    ended = _newest(client)
    assert ended["state"] == "ended_unknown"

    noted = confirm(client, ended, notes="Was not at home", elapsed_s=200).json()
    [asking] = incidents_of(bench.factory, AlertCategory.PRINT_ENDED_UNKNOWN)
    assert (noted["notes"], asking.handled_at) == ("Was not at home", None)

    confirm(client, noted, outcome="failed")
    [answered] = incidents_of(bench.factory, AlertCategory.PRINT_ENDED_UNKNOWN)
    assert answered.handled_at is not None


def test_counting_the_copies_answers_how_it_went(
    client: TestClient, bench: Bench, others: Others
) -> None:
    revision = uuid4()
    plate = others.add_plate((revision, 2), grams=("41.71",))
    bench.see(look(0))
    bench.see(look(300, PrinterStatus.IDLE))
    ended = _newest(client)
    matched = client.put(
        f"{ATTEMPTS}/{ended['id']}/match",
        json={"version": ended["version"], "plate_id": str(plate)},
    ).json()

    # The form lists every part, also one the owner said nothing about.
    listed = confirm(client, matched, contents=[{"revision_id": str(revision)}]).json()
    [asking] = incidents_of(bench.factory, AlertCategory.PRINT_ENDED_UNKNOWN)
    assert asking.handled_at is None

    confirm(client, listed, contents=[{"revision_id": str(revision), "good": 1, "failed": 1}])
    [answered] = incidents_of(bench.factory, AlertCategory.PRINT_ENDED_UNKNOWN)
    assert answered.handled_at is not None


def test_merging_with_a_confirmed_print_leaves_what_the_observed_one_raised(
    client: TestClient, bench: Bench, others: Others
) -> None:
    """A merge confirms nothing, and the printer still says that it is paused."""
    _pause(bench)
    observed = _newest(client)
    manual = log_print(
        client,
        name="Bracket",
        printer_id=observed["printer_id"],
        started_at=look(0).observed_at.isoformat(),
        ended_at=look(20).observed_at.isoformat(),
    )
    lines = [{"spool_id": str(uuid4()), "channel": 1, "grams": "10"}]
    settled = confirm(client, manual, lines=lines).json()

    merged = client.post(
        f"{ATTEMPTS}/{settled['id']}/merge",
        json={"version": settled["version"], "other_attempt_id": observed["id"]},
    )

    assert merged.status_code == 200, merged.text
    [paused] = incidents_of(bench.factory, AlertCategory.NEEDS_ATTENTION)
    assert paused.attempt_id == UUID(observed["id"])
    assert paused.resolved_at is None


def test_merging_with_a_running_record_still_asks_how_it_went(
    client: TestClient, bench: Bench, others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(print_times, "utc_now", bench.server_now)
    bench.see(look(0))
    bench.see(look(300, PrinterStatus.IDLE))
    noted = confirm(client, _newest(client), notes="Was not at home").json()
    started = log_print(
        client,
        name="Bracket",
        status="started",
        printer_id=noted["printer_id"],
        started_at=look(0).observed_at.isoformat(),
        ended_at=None,
    )

    merged = client.post(
        f"{ATTEMPTS}/{noted['id']}/merge",
        json={"version": noted["version"], "other_attempt_id": started["id"]},
    )

    assert merged.status_code == 200, merged.text
    assert merged.json()["state"] == "ended_unknown"
    [asking] = incidents_of(bench.factory, AlertCategory.PRINT_ENDED_UNKNOWN)
    assert asking.handled_at is None


def _end(attempt: dict[str, Any]) -> tuple[bool, str | None, str | None]:
    after, by = attempt["ended_after"], attempt["ended_by"]

    # Hours and minutes of the recording, which has the clock of Brussels in winter.
    return attempt["end_seen"], after and after[11:19], by and by[11:19]


def test_the_recording_loses_the_first_end_and_sees_the_second(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()

    for _ in range(10):
        loop.run(session_factory)

    failed = _newest(client)

    for _ in range(3):
        loop.run(session_factory)

    finished = _newest(client)

    # Step 9: "Print failed, before 18:36", last seen printing at 18:31.
    assert (failed["state"], _end(failed)) == ("failed", (False, "17:31:30", "17:36:00"))
    assert failed["elapsed_s"] is None
    # Step 12: "Finished 19:30", although the recording's steps lie 15 minutes apart.
    assert (finished["state"], _end(finished)) == ("succeeded", (True, None, "18:30:00"))


def test_an_end_seen_live_is_one_moment(client: TestClient, bench: Bench, others: Others) -> None:
    bench.see(look(0, progress=0))
    assert _end(_newest(client)) == (False, None, None)

    bench.see(look(4, PrinterStatus.FINISHED))

    ended = _newest(client)
    assert _end(ended) == (True, None, "17:00:04")
    assert ended["elapsed_s"] == 4


@pytest.mark.parametrize("status", [PrinterStatus.FINISHED, PrinterStatus.IDLE])
def test_an_end_after_a_silence_has_two_moments(
    client: TestClient, bench: Bench, others: Others, status: PrinterStatus
) -> None:
    bench.see(look(0))
    bench.see(look(300, status))

    assert _end(_newest(client)) == (False, "17:00:00", "17:05:00")


def test_the_printer_going_idle_never_shows_when_the_print_ended(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0))
    bench.see(look(4, PrinterStatus.IDLE))

    assert _end(_newest(client)) == (False, "17:00:00", "17:00:04")
