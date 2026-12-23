"""Two different prints stay two, also without names, and half a name never splits one (I407)."""

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from filamentry.printer import cc2_identity
from filamentry.printer.cc2_identity import PrintIdentity
from filamentry.printer.cc2_status import Snapshot, kept_fields
from tests.test_printer_cc2_fixes_prints import Attempts, Look, attempts, look
from tests.test_printer_cc2_support import FakePrinter, fake_printer, job, machine, printing

__all__ = ["attempts", "fake_printer", "look"]

NAME = job(1)["filename"]
BOTH = job(1)
ONLY_ID = {"uuid": job(1)["uuid"]}
ONLY_FILE = {"filename": NAME}
NAMELESS: dict[str, Any] = {}

FINISHED = machine(2, 2077, progress=100)
IDLE_PUSH = {"machine_status": {"status": 1, "sub_status": 0}}


def running_at(progress: int) -> dict[str, Any]:
    return machine(2, 2075, progress=progress)


def said(machine_status: dict[str, Any], print_status: dict[str, Any]) -> dict[str, Any]:
    return printing(machine_status=machine_status, print_status=print_status)


@pytest.fixture
def no_name_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cc2_identity, "_NAME_WAIT", timedelta(0))


# Two different prints


@pytest.mark.postgres
@pytest.mark.usefixtures("no_name_wait")
def test_a_nameless_print_after_an_idle_between_two_looks_is_another_print(
    look: Look, attempts: Attempts, fake_printer: FakePrinter
) -> None:
    look(said(running_at(45), BOTH))

    # Further than the old print was, so only the idle tells them apart.
    fake_printer.push(IDLE_PUSH)
    look(said(running_at(50), NAMELESS))
    look(said(running_at(60), NAMELESS))
    assert attempts() == [("ended_unknown", NAME), ("running", None)]

    look(said(FINISHED, NAMELESS))
    assert attempts() == [("ended_unknown", NAME), ("succeeded", None)]


@pytest.mark.postgres
@pytest.mark.usefixtures("no_name_wait")
def test_progress_that_fell_during_a_restart_is_another_print(
    look: Look, attempts: Attempts
) -> None:
    look(said(running_at(80), BOTH))
    look(said(running_at(5), NAMELESS), after_restart=True)
    look(said(running_at(50), NAMELESS))

    assert attempts() == [("ended_unknown", NAME), ("running", None)]


@pytest.mark.postgres
def test_what_was_proven_before_a_restart_still_counts_after_it(
    look: Look, attempts: Attempts, monkeypatch: pytest.MonkeyPatch
) -> None:
    look(said(running_at(80), BOTH))

    # Its name is still awaited when the app restarts.
    look(said(running_at(3), NAMELESS))
    monkeypatch.setattr(cc2_identity, "_NAME_WAIT", timedelta(0))
    look(said(running_at(90), NAMELESS), after_restart=True)

    assert attempts() == [("ended_unknown", NAME), ("running", None)]


@pytest.mark.postgres
@pytest.mark.usefixtures("no_name_wait")
def test_a_print_that_went_on_during_a_restart_stays_one_print(
    look: Look, attempts: Attempts
) -> None:
    look(said(running_at(45), BOTH))
    look(said(running_at(50), NAMELESS), after_restart=True)
    look(said(running_at(55), BOTH))

    assert attempts() == [("running", NAME)]


# Half a name


@pytest.mark.postgres
@pytest.mark.parametrize(
    "names",
    [
        (ONLY_ID, BOTH, ONLY_FILE),
        (ONLY_FILE, BOTH, ONLY_ID),
        (ONLY_ID, ONLY_FILE, BOTH),
        (ONLY_FILE, ONLY_ID, BOTH),
    ],
)
def test_statuses_that_each_name_a_part_are_one_print(
    look: Look, attempts: Attempts, names: tuple[dict[str, Any], ...]
) -> None:
    for minute, print_status in enumerate(names):
        look(said(running_at(45 + minute), print_status))

    look(said(FINISHED, names[-1]))

    # The name of an attempt is the one it started with.
    assert attempts() == [("succeeded", names[0].get("filename"))]


# An end without a name, after a gap


@pytest.mark.postgres
def test_an_end_whose_name_follows_after_a_restart_still_counts(
    look: Look, attempts: Attempts
) -> None:
    look(said(running_at(98), BOTH))
    look(said(FINISHED, NAMELESS), after_restart=True)
    assert attempts() == [("running", NAME)]

    look(said(FINISHED, BOTH))
    assert attempts() == [("succeeded", NAME)]


@pytest.mark.postgres
def test_an_end_whose_name_follows_is_not_hidden_by_idle(
    look: Look, attempts: Attempts, fake_printer: FakePrinter
) -> None:
    look(said(running_at(98), BOTH))
    look(said(FINISHED, NAMELESS), after_restart=True)
    fake_printer.pushes_before[2005] = IDLE_PUSH
    look(said(FINISHED, BOTH))

    assert attempts() == [("succeeded", NAME)]


def test_an_end_that_never_gets_a_name_is_reported_as_unproven() -> None:
    identity = PrintIdentity()

    def end_at(minute: int) -> tuple[bool, str | None]:
        snapshot = Snapshot(
            received_at=datetime(2026, 1, 1, 12, minute, tzinfo=UTC),
            fields=kept_fields(said(FINISHED, NAMELESS)),
        )
        result = identity.identified(snapshot).identity

        return result.is_decided, result.remark

    is_decided, _ = end_at(0)
    assert not is_decided

    is_decided, remark = end_at(2)
    assert is_decided
    assert remark


# What is remembered over a restart


@pytest.mark.parametrize("state", [{}, {"print_progress": "far"}, {"print_progress": None}])
def test_an_unreadable_memory_is_no_memory(state: dict[str, Any]) -> None:
    assert PrintIdentity(state).resume_state() == PrintIdentity().resume_state()
