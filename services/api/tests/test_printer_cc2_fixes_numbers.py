"""The number of a print tells whether two statuses are about the same one, whatever their names."""

from datetime import timedelta
from select import select as select_ready
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.printer import cc2_identity
from filamentry.printer.cc2_link import Cc2Link
from filamentry.printer.contracts import AttemptState, PrinterObservation, PrinterStatus
from filamentry.printer.models import Job, Printer
from tests.test_printer_cc2_fixes_prints import Attempts, Look, attempts
from tests.test_printer_cc2_fixes_prints import look as cc2_look
from tests.test_printer_cc2_support import FakePrinter, fake_printer, job, machine, printing
from tests.test_printer_support import (
    Bench,
    Others,
    attempts_of,
    bench,
    look,
    others,
    printer_settings,
)

pytestmark = pytest.mark.postgres
__all__ = ["attempts", "bench", "cc2_look", "fake_printer", "others", "printer_settings"]

ATTEMPTS = "/api/v1/printer/attempts"

FIRST = job(1)["filename"]
SECOND = job(2)["filename"]
NAMELESS: dict[str, Any] = {}

FINISHED = machine(2, 2077, progress=100)
IDLE = machine(1, progress=100)
UNREADABLE = {"error_code": 7}


def running_at(progress: int) -> dict[str, Any]:
    return machine(2, 2075, progress=progress)


def said(machine_status: dict[str, Any], print_status: dict[str, Any]) -> dict[str, Any]:
    return printing(machine_status=machine_status, print_status=print_status)


def numbered(observation: PrinterObservation, number: int) -> PrinterObservation:
    return observation.model_copy(update={"print_number": number})


def unnamed(seconds: int, number: int, **more: Any) -> PrinterObservation:
    """A status that says nothing about which print it is, except for its number."""
    return numbered(look(seconds, **more), number).model_copy(update={"job": None})


@pytest.fixture
def no_name_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cc2_identity, "_NAME_WAIT", timedelta(0))


def _answer_status_once(printer: FakePrinter, patched: pytest.MonkeyPatch) -> None:
    """The first question about the status gets its answer; the next one gets an error."""
    reply = printer._reply

    def reply_once(topic: str, payload: bytes, flags: int) -> None:
        reply(topic, payload, flags)

        if printer.published[-1].message.get("method") == 1002:
            printer.results[1002] = UNREADABLE

    patched.setattr(printer, "_reply", reply_once)


def _read_until_quiet(patched: pytest.MonkeyPatch) -> None:
    """The app also reads the answer that is still on its way, as with a slow worker."""

    def has_data(link: Cc2Link) -> bool:
        connection = link._client.socket()

        return connection is not None and bool(select_ready([connection], [], [], 0.3)[0])

    patched.setattr(Cc2Link, "_has_data", has_data)


def _end_by_owner(client: TestClient) -> None:
    [running] = client.get(ATTEMPTS).json()["items"]
    response = client.post(
        f"{ATTEMPTS}/{running['id']}/confirm",
        json={"version": running["version"], "outcome": "succeeded"},
        headers={"Idempotency-Key": str(uuid4())},
    )
    assert response.status_code == 200, response.text


# A name that comes after the wait


@pytest.mark.usefixtures("no_name_wait")
@pytest.mark.parametrize("named", [job(1), {"filename": FIRST}])
def test_a_name_after_the_wait_belongs_to_the_nameless_print(
    cc2_look: Look,
    attempts: Attempts,
    session_factory: sessionmaker[Session],
    named: dict[str, Any],
) -> None:
    for progress, print_status in ((45, NAMELESS), (46, NAMELESS), (47, named), (48, named)):
        cc2_look(said(running_at(progress), print_status))

    assert attempts() == [("running", FIRST)]

    with session_factory() as session:
        known = session.scalars(select(Job)).one()
        assert (known.label, known.external_id) == (FIRST, named.get("uuid"))

    cc2_look(said(FINISHED, named))
    assert attempts() == [("succeeded", FIRST)]


@pytest.mark.usefixtures("no_name_wait")
def test_an_end_that_brings_the_name_ends_the_nameless_print(
    cc2_look: Look, attempts: Attempts
) -> None:
    cc2_look(said(running_at(98), NAMELESS))
    cc2_look(said(FINISHED, job(1)))

    assert attempts() == [("succeeded", FIRST)]


@pytest.mark.usefixtures("no_name_wait")
def test_a_name_after_an_idle_does_not_belong_to_the_nameless_print(
    cc2_look: Look, attempts: Attempts, fake_printer: FakePrinter
) -> None:
    cc2_look(said(running_at(45), NAMELESS))
    fake_printer.push({"machine_status": {"status": 1, "sub_status": 0}})
    cc2_look(said(running_at(47), job(1)))

    assert attempts() == [("ended_unknown", None), ("running", FIRST)]


def test_a_late_name_that_was_printed_before_is_its_next_occurrence(
    bench: Bench, others: Others
) -> None:
    bench.see(numbered(look(0), 1))
    bench.see(numbered(look(10, PrinterStatus.IDLE), 2))

    for _ in range(2):
        bench.see(unnamed(20, 2))
        bench.see(numbered(look(30), 2))

    with bench.factory() as session:
        jobs = session.scalars(select(Job).order_by(Job.first_seen_at))
        assert [(item.external_id, item.occurrence) for item in jobs] == [
            ("job-1", 1),
            ("job-1", 2),
        ]


# A print the owner closed


@pytest.mark.usefixtures("no_name_wait")
@pytest.mark.parametrize("before", [job(1), NAMELESS])
def test_a_print_the_owner_closed_stays_closed_without_its_name_after_a_restart(
    client: TestClient, cc2_look: Look, attempts: Attempts, before: dict[str, Any]
) -> None:
    cc2_look(said(running_at(45), before))
    _end_by_owner(client)

    cc2_look(said(running_at(46), NAMELESS), after_restart=True)
    cc2_look(said(running_at(47), NAMELESS))
    cc2_look(said(running_at(48), job(1)))
    cc2_look(said(running_at(49), job(1)))
    assert attempts() == [("succeeded", FIRST)]

    # The next one is really another print.
    cc2_look(said(IDLE, NAMELESS))
    cc2_look(said(running_at(50), NAMELESS))
    assert attempts() == [("succeeded", FIRST), ("running", None)]


# Another number without a name


@pytest.mark.usefixtures("no_name_wait")
@pytest.mark.parametrize(
    "push",
    [
        # Half of the new name.
        {"print_status": {"filename": SECOND}},
        # Nothing that proves another print: only the full status after it has the new name.
        {"machine_status": {"progress": 44}},
    ],
)
def test_a_name_read_just_before_the_connection_failed_still_tells_two_prints_apart(
    cc2_look: Look,
    attempts: Attempts,
    fake_printer: FakePrinter,
    session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    push: dict[str, Any],
) -> None:
    cc2_look(said(running_at(45), job(1)))
    fake_printer.wait_until_quiet()

    # The change makes the app ask for a full status, which names the second print. The answer to
    # the question after it ends the look before anything was reported.
    with monkeypatch.context() as patched:
        _answer_status_once(fake_printer, patched)
        _read_until_quiet(patched)
        fake_printer.push(push)
        cc2_look(said(running_at(46), job(2)))

    with session_factory.begin() as session:
        printer = session.scalars(select(Printer)).one()
        assert printer.consecutive_failures == 1
        # The next look does not wait.
        printer.retry_after = None
        printer.camera_retry_after = None

    assert attempts() == [("running", FIRST)]

    cc2_look(said(running_at(47), NAMELESS))
    assert attempts() == [("ended_unknown", FIRST), ("running", None)]

    cc2_look(said(running_at(48), job(2)))
    cc2_look(said(FINISHED, NAMELESS))
    assert attempts() == [("ended_unknown", FIRST), ("succeeded", SECOND)]


def test_an_end_with_another_number_is_not_given_to_the_running_print(
    bench: Bench, others: Others
) -> None:
    bench.see(numbered(look(0), 1))
    bench.see(unnamed(10, 2, status=PrinterStatus.FINISHED))

    (attempt,) = attempts_of(bench.factory)
    assert attempt.state == AttemptState.ENDED_UNKNOWN


def test_the_same_statuses_again_change_nothing(bench: Bench, others: Others) -> None:
    statuses = [
        unnamed(0, 1),
        numbered(look(10), 1),
        unnamed(20, 2),
        numbered(look(30, job="job-2", label="Lid"), 2),
        unnamed(40, 2, status=PrinterStatus.FINISHED),
    ]

    def stored() -> list[tuple[Any, ...]]:
        return [
            (item.id, item.state, item.label, item.version) for item in attempts_of(bench.factory)
        ]

    for status in statuses:
        bench.see(status)

    before = stored()
    assert [(state, label) for _, state, label, _ in before] == [
        (AttemptState.ENDED_UNKNOWN, "Bracket"),
        (AttemptState.SUCCEEDED, "Lid"),
    ]

    for status in statuses:
        bench.see(status)

    assert stored() == before
