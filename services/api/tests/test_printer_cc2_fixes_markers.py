"""What the CC2 provider knows about a print beside its name: that it is another one, and that
its start was not seen (I407)."""

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.printer import cc2_identity, observer
from filamentry.printer.contracts import (
    ProviderDataError,
    RaisedFinding,
)
from filamentry.printer.models import Attempt, Printer
from tests.test_printer_cc2_fixes_prints import Attempts, Look, attempts, look
from tests.test_printer_cc2_support import FakePrinter, fake_printer, job, machine, printing
from tests.test_printer_support import ScriptedPrinter
from tests.test_printer_support import look as status_at

__all__ = ["attempts", "fake_printer", "look"]

NAME = job(1)["filename"]
BOTH = job(1)
NAMELESS: dict[str, Any] = {}

PREPARING = machine(2, 1045, progress=0)
FINISHED = machine(2, 2077, progress=100)
IDLE_PUSH = {"machine_status": {"status": 1, "sub_status": 0}}
UNREADABLE = {"error_code": 7}


def running_at(progress: int) -> dict[str, Any]:
    return machine(2, 2075, progress=progress)


def said(machine_status: dict[str, Any], print_status: dict[str, Any]) -> dict[str, Any]:
    return printing(machine_status=machine_status, print_status=print_status)


@pytest.fixture
def no_name_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cc2_identity, "_NAME_WAIT", timedelta(0))


# Another print


@pytest.mark.postgres
@pytest.mark.usefixtures("no_name_wait")
def test_two_nameless_prints_with_an_idle_in_between_are_two_attempts(
    look: Look, attempts: Attempts, fake_printer: FakePrinter
) -> None:
    look(said(running_at(45), NAMELESS))
    look(said(running_at(46), NAMELESS))
    assert attempts() == [("running", None)]

    fake_printer.push(IDLE_PUSH)
    look(said(running_at(50), NAMELESS))
    look(said(running_at(51), NAMELESS))
    assert attempts() == [("ended_unknown", None), ("running", None)]

    look(said(FINISHED, NAMELESS))
    assert attempts() == [("ended_unknown", None), ("succeeded", None)]


@pytest.mark.postgres
@pytest.mark.usefixtures("no_name_wait")
def test_the_end_of_the_next_nameless_print_is_not_given_to_the_one_before(
    look: Look, attempts: Attempts, fake_printer: FakePrinter
) -> None:
    look(said(running_at(45), NAMELESS))

    fake_printer.push(IDLE_PUSH)
    look(said(FINISHED, NAMELESS))

    assert attempts() == [("ended_unknown", None)]


@pytest.mark.postgres
@pytest.mark.usefixtures("no_name_wait")
def test_an_idle_seen_just_before_a_failed_look_still_proves_another_print(
    look: Look,
    attempts: Attempts,
    fake_printer: FakePrinter,
    session_factory: sessionmaker[Session],
) -> None:
    look(said(running_at(45), BOTH))

    fake_printer.push(IDLE_PUSH)
    look(UNREADABLE)

    with session_factory.begin() as session:
        printer = session.scalars(select(Printer)).one()
        assert printer.consecutive_failures == 1
        # The next look does not wait.
        printer.retry_after = None
        printer.camera_retry_after = None

    look(said(running_at(60), NAMELESS))

    assert fake_printer.connections == 2
    assert attempts() == [("ended_unknown", NAME), ("running", None)]


# A start that was not seen


@pytest.mark.postgres
@pytest.mark.parametrize(("waited", "is_restarted"), [(False, False), (True, False), (True, True)])
def test_a_print_that_waited_for_its_name_has_no_duration(
    look: Look, session_factory: sessionmaker[Session], waited: bool, is_restarted: bool
) -> None:
    if waited:
        look(said(PREPARING, NAMELESS))

    look(said(running_at(0), BOTH), after_restart=is_restarted)
    look(said(FINISHED, BOTH))

    with session_factory() as session:
        attempt = session.scalars(select(Attempt)).one()

    assert attempt.state == "succeeded"
    assert attempt.joined_late == waited
    assert (attempt.elapsed_s is None) == waited


@pytest.mark.postgres
def test_the_print_after_one_that_waited_for_its_name_has_a_duration(
    look: Look, session_factory: sessionmaker[Session]
) -> None:
    look(said(PREPARING, NAMELESS))
    look(said(running_at(0), BOTH))
    look(said(FINISHED, BOTH))
    look(said(running_at(0), job(2)))
    look(said(FINISHED, job(2)))

    with session_factory() as session:
        newest = session.scalars(select(Attempt).order_by(Attempt.started_at.desc())).first()

    assert newest is not None
    assert (newest.label, newest.elapsed_s is None) == (job(2)["filename"], False)


# What a failed look may keep


class Resumable(ScriptedPrinter):
    def resume_state(self) -> dict[str, str | int]:
        return {"step": 4}


class WithoutFindings(Resumable):
    def raised_findings(self) -> tuple[RaisedFinding, ...]:
        raise ProviderDataError


def _state_after(printer: ScriptedPrinter) -> dict[str, str | int]:
    return observer._look(printer, telemetry=True, camera=False).resume_state


def test_the_position_of_a_look_that_is_dropped_is_not_kept() -> None:
    seen = status_at(0)

    assert _state_after(Resumable(next_look=seen)) == {"step": 4}
    assert _state_after(Resumable(next_look=ProviderDataError())) == {"step": 4}
    # Read, but not stored: this step has to be asked again.
    assert _state_after(WithoutFindings(next_look=seen)) == {}
