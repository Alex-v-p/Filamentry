"""Prints that look like the one before them (review C6, C7) and the end of the recording (C8)."""

from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from filamentry.printer.contracts import AttemptState, PrinterStatus
from filamentry.printer.observer import Observation
from filamentry.printer.replay import LAST_STEP
from tests.test_printer_support import (
    Bench,
    Others,
    attempts_of,
    bench,
    look,
    others,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings", "replay_requests"]

ATTEMPTS = "/api/v1/printer/attempts"


def _end_by_owner(client: TestClient) -> None:
    [running] = client.get(ATTEMPTS).json()["items"]
    client.post(
        f"{ATTEMPTS}/{running['id']}/confirm",
        json={"version": running["version"], "outcome": "succeeded"},
        headers={"Idempotency-Key": str(uuid4())},
    )


@pytest.mark.parametrize("between", [PrinterStatus.IDLE, PrinterStatus.FINISHED])
def test_a_reprint_without_id_is_seen_after_the_owner_ended_the_first(
    client: TestClient, bench: Bench, others: Others, between: PrinterStatus
) -> None:
    bench.see(look(0, job=None, progress=30))
    _end_by_owner(client)

    # The printer still shows the job the owner ended: that is not a second print.
    bench.see(look(10, job=None, progress=31))
    assert len(attempts_of(bench.factory)) == 1

    bench.see(look(20, between, job=None, progress=None))
    bench.see(look(1000, job=None, progress=5))

    assert [item.state for item in attempts_of(bench.factory)] == [
        AttemptState.SUCCEEDED,
        AttemptState.RUNNING,
    ]


def test_an_id_that_the_owner_ended_stays_ended_after_a_wrong_idle(
    client: TestClient, bench: Bench, others: Others
) -> None:
    bench.see(look(0, progress=30))
    _end_by_owner(client)
    bench.see(look(10, PrinterStatus.IDLE))
    bench.see(look(20, progress=31))

    assert len(attempts_of(bench.factory)) == 1


@pytest.mark.parametrize(("progress", "is_marked"), [(31, True), (0.5, False)])
def test_an_id_that_returns_part_way_is_a_possible_duplicate(
    bench: Bench, others: Others, progress: float, is_marked: bool
) -> None:
    bench.see(look(0, progress=30))
    bench.see(look(10, PrinterStatus.IDLE))
    bench.see(look(20, progress=progress))

    first, second = attempts_of(bench.factory)

    assert first.state == AttemptState.ENDED_UNKNOWN
    assert second.possible_duplicate == is_marked


def test_the_demo_printer_says_that_its_recording_has_ended(
    client: TestClient,
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()
    messages = []

    # One round more than there are steps: the message must stay.
    for _ in range(LAST_STEP + 2):
        loop.run(session_factory)
        printers = client.get("/api/v1/printer/printers").json()["items"]
        [demo] = [item for item in printers if item["provider"] == "replay"]
        messages.append(demo["connection"]["diagnostics"])

    assert not any(messages[:LAST_STEP])
    assert messages[LAST_STEP] and messages[LAST_STEP] == messages[LAST_STEP + 1]
