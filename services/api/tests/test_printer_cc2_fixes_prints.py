"""A status without the print's name neither splits a print nor joins two of them (I407)."""

from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.settings import get_settings
from filamentry.printer import cc2_identity
from filamentry.printer.cc2_identity import PrintIdentity
from filamentry.printer.cc2_status import Snapshot, kept_fields
from filamentry.printer.config import get_printer_settings
from filamentry.printer.contracts import ObservedJob, PrinterStatus
from filamentry.printer.models import Attempt
from filamentry.printer.observer import Observation
from tests.test_printer_cc2_support import (
    ACCESS_CODE,
    SERIAL,
    FakePrinter,
    fake_printer,
    job,
    machine,
    observer_of,
    printing,
)

__all__ = ["fake_printer"]

NEVER = 3600
NAMELESS = 0
OLD = 1
NEW = 2

IDLE = machine(1, progress=100)
PREPARING = machine(2, 1045, progress=0)
FINISHED = machine(2, 2077, progress=100)

UNNAMED = ObservedJob(external_id=None, label=None)


def running_at(progress: int) -> dict[str, Any]:
    return machine(2, 2075, progress=progress)


def status_of(machine_status: dict[str, Any], print_number: int) -> dict[str, Any]:
    return printing(machine_status=machine_status, print_status=job(print_number))


type Look = Callable[..., None]
type Attempts = Callable[[], list[tuple[str, str | None]]]


@pytest.fixture
def look(
    session_factory: sessionmaker[Session],
    fake_printer: FakePrinter,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Look]:
    """One round of the worker's loop, after the printer changed to the given full status."""
    for name, value in {
        "CC2_ENABLED": "true",
        "CC2_HOST": "localhost",
        "CC2_ACCESS_CODE": ACCESS_CODE,
        "PRINTER_CC2_SERIAL": SERIAL,
        "PRINTER_CC2_MQTT_PORT": str(fake_printer.port),
        "PRINTER_CC2_CAMERA_PORT": "9",
        "PRINTER_CC2_REFRESH_S": "0.0001",
    }.items():
        monkeypatch.setenv(f"FILAMENTRY_{name}", value)

    get_settings.cache_clear()
    get_printer_settings.cache_clear()
    loop = Observation()

    def run(status: dict[str, Any], *, after_restart: bool = False) -> None:
        fake_printer.results[1002] = status

        if after_restart:
            loop.close()

        loop.run(session_factory)

    yield run

    loop.close()
    get_printer_settings.cache_clear()


@pytest.fixture
def attempts(session_factory: sessionmaker[Session]) -> Attempts:
    def read() -> list[tuple[str, str | None]]:
        with session_factory() as session:
            found = session.scalars(select(Attempt).order_by(Attempt.started_at))
            return [(attempt.state, attempt.label) for attempt in found]

    return read


# What the app stores


@pytest.mark.postgres
@pytest.mark.parametrize(
    "print_status",
    [None, {}, "unreadable", job(NAMELESS), {"filename": 12, "uuid": None}],
)
@pytest.mark.parametrize("after_restart", [False, True])
def test_one_status_without_a_name_leaves_the_running_print_alone(
    look: Look, attempts: Attempts, print_status: object, after_restart: bool
) -> None:
    look(status_of(running_at(45), OLD))
    look(
        printing(machine_status=running_at(46), print_status=print_status),
        after_restart=after_restart,
    )
    assert attempts() == [("running", job(OLD)["filename"])]

    look(status_of(running_at(47), OLD))
    assert attempts() == [("running", job(OLD)["filename"])]


@pytest.mark.postgres
def test_a_print_that_gets_its_name_later_is_one_attempt(look: Look, attempts: Attempts) -> None:
    look(status_of(IDLE, NAMELESS))
    look(status_of(PREPARING, NAMELESS))
    look(status_of(running_at(0), NAMELESS))
    look(status_of(running_at(1), NEW))

    assert attempts() == [("running", job(NEW)["filename"])]


@pytest.mark.postgres
def test_the_end_of_a_print_counts_when_its_name_is_missing(look: Look, attempts: Attempts) -> None:
    look(status_of(running_at(98), OLD))
    look(status_of(FINISHED, NAMELESS))

    assert attempts() == [("succeeded", job(OLD)["filename"])]


@pytest.mark.postgres
def test_the_end_of_a_nameless_new_print_is_not_given_to_the_one_before(
    look: Look, attempts: Attempts
) -> None:
    look(status_of(running_at(80), OLD))
    look(status_of(running_at(0), NAMELESS))
    assert attempts() == [("running", job(OLD)["filename"])]

    look(status_of(FINISHED, NAMELESS))
    assert attempts() == [("ended_unknown", job(OLD)["filename"])]


@pytest.mark.postgres
def test_a_print_that_never_gets_a_name_is_followed_as_unnamed(
    look: Look, attempts: Attempts, monkeypatch: pytest.MonkeyPatch
) -> None:
    look(status_of(running_at(80), OLD))
    monkeypatch.setattr(cc2_identity, "_NAME_WAIT", timedelta(0))
    look(status_of(running_at(0), NAMELESS))
    look(status_of(running_at(50), NAMELESS))
    look(status_of(FINISHED, NAMELESS))

    assert attempts() == [("ended_unknown", job(OLD)["filename"]), ("succeeded", None)]


@pytest.mark.postgres
def test_an_end_after_a_gap_needs_more_than_the_same_file_name(
    look: Look, attempts: Attempts
) -> None:
    without_id = {"filename": "again.gcode"}
    look(printing(machine_status=running_at(45), print_status=without_id))
    look(printing(machine_status=FINISHED, print_status=without_id), after_restart=True)

    assert attempts() == [("ended_unknown", "again.gcode")]


@pytest.mark.postgres
def test_an_end_without_an_id_counts_when_the_print_was_followed(
    look: Look, attempts: Attempts
) -> None:
    without_id = {"filename": "again.gcode"}
    look(printing(machine_status=running_at(98), print_status=without_id))
    look(printing(machine_status=FINISHED, print_status=without_id))

    assert attempts() == [("succeeded", "again.gcode")]


# What happened between two looks


@pytest.mark.parametrize(
    "push",
    [
        # Idle in between, with the name cleared or not.
        {"machine_status": {"status": 1, "sub_status": 0}},
        {"machine_status": {"status": 1}, "print_status": {"filename": "", "uuid": ""}},
        # A name that differs, also before the ID follows.
        {"print_status": {"filename": job(NEW)["filename"]}},
        {"machine_status": {"progress": 0}},
    ],
)
def test_a_change_that_shows_another_print_is_remembered(
    fake_printer: FakePrinter, push: dict[str, Any]
) -> None:
    fake_printer.results[1002] = status_of(running_at(45), OLD)
    observer = observer_of(fake_printer)
    observer.observe()

    # The full status after it has no name and looks like the old print going on.
    fake_printer.results[1002] = status_of(running_at(45), NAMELESS)
    fake_printer.push(push)
    undecided = observer.observe()

    assert (undecided.status.value, undecided.job) == (PrinterStatus.UNKNOWN, None)
    assert undecided.diagnostics

    fake_printer.results[1002] = status_of(FINISHED, NAMELESS)
    assert observer.observe().job == UNNAMED


def test_a_known_end_survives_a_connection_that_drops_with_it(fake_printer: FakePrinter) -> None:
    fake_printer.results[1002] = status_of(running_at(99), OLD)
    observer = observer_of(fake_printer, cc2_refresh_s=NEVER)
    observer.observe()

    fake_printer.wait_until_quiet()
    fake_printer.push({"machine_status": {"sub_status": 2077, "progress": 100}})
    # Not a packet the app accepts: it ends the connection.
    fake_printer.send_packet(0, b"")
    ended = observer.observe()

    assert ended.status.value is PrinterStatus.FINISHED
    assert ended.job is not None and ended.job.external_id == job(OLD)["uuid"]

    fake_printer.results[1002] = status_of(IDLE, OLD)
    assert observer.observe().status.value is PrinterStatus.IDLE
    assert fake_printer.connections == 2


# How long a missing name is waited for


def identified(
    identity: PrintIdentity, minute: int, machine_status: dict[str, Any], print_status: Any
) -> tuple[bool, ObservedJob | None]:
    """Whether the app says which print it is, and what it says."""
    snapshot = Snapshot(
        received_at=datetime(2026, 1, 1, 12, minute, tzinfo=UTC),
        fields=kept_fields(printing(machine_status=machine_status, print_status=print_status)),
    )
    result = identity.identified(snapshot).identity

    return result.is_decided, result.job


def test_a_missing_name_is_waited_for_but_not_for_ever() -> None:
    identity = PrintIdentity()

    # Heating up can take long, and the name often follows later.
    assert identified(identity, 0, PREPARING, {}) == (False, None)
    assert identified(identity, 0, running_at(0), {}) == (False, None)
    assert identified(identity, 5, running_at(4), {}) == (True, None)


def test_the_same_file_name_does_not_join_a_new_print_to_the_one_before() -> None:
    identity = PrintIdentity()
    only_file = {"filename": job(OLD)["filename"]}

    identified(identity, 0, running_at(80), only_file)
    identified(identity, 1, running_at(0), {})

    assert identified(identity, 2, FINISHED, only_file) == (True, UNNAMED)


def test_half_a_name_that_cannot_be_compared_is_a_missing_name() -> None:
    identity = PrintIdentity()
    only_file = {"filename": job(OLD)["filename"]}
    only_id = {"uuid": job(OLD)["uuid"]}
    known = ObservedJob(external_id=None, label=job(OLD)["filename"])

    identified(identity, 0, running_at(45), only_file)

    assert identified(identity, 1, running_at(46), only_id) == (True, known)
    assert identified(identity, 2, FINISHED, only_id) == (True, known)


def test_a_small_step_back_in_progress_is_still_the_same_print() -> None:
    identity = PrintIdentity()
    known = ObservedJob(external_id=job(OLD)["uuid"], label=job(OLD)["filename"])
    identified(identity, 0, running_at(45), job(OLD))

    assert identified(identity, 1, running_at(44), {}) == (True, known)
    assert identified(identity, 2, running_at(3), {}) == (False, None)
