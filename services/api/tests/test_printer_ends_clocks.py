"""The two clocks of a printer, what counts as a connection, and hanging up at the end."""

import atexit
from collections.abc import Callable
from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import printer_clock
from filamentry.core.clock import utc_now
from filamentry.core.jobs import JobRegistry
from filamentry.core.signals import Reading, SignalState
from filamentry.printer import jobs, registry
from filamentry.printer import service as printers
from filamentry.printer.models import Printer
from filamentry.printer.observer import Observation
from tests.test_printer_support import (
    Bench,
    Others,
    ScriptedPrinter,
    bench,
    look,
    others,
    printer_settings,
    replay_requests,
)

pytestmark = pytest.mark.postgres
__all__ = ["bench", "others", "printer_settings", "replay_requests"]


def _printer(factory: sessionmaker[Session], key: str) -> Printer:
    with factory() as session:
        return session.scalars(select(Printer).where(Printer.key == key)).one()


def _add_silence(factory: sessionmaker[Session], silence: timedelta) -> None:
    with factory.begin() as session:
        for printer in session.scalars(select(Printer)):
            assert printer.clock_wall_at is not None
            printer.clock_wall_at -= silence


def test_the_recording_has_a_present_and_a_furthest_moment(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    loop = Observation()

    for _ in range(5):
        loop.run(session_factory)

    demo = _printer(session_factory, "replay-bench")
    _add_silence(session_factory, timedelta(minutes=2))

    with session_factory() as session:
        present = printers.present_moment(session, demo.id)
        furthest = printers.furthest_moment(session, demo.id)

    assert furthest.isoformat() == "2026-01-15T17:21:00+00:00"
    assert timedelta(minutes=2) <= present - furthest < timedelta(minutes=3)


def test_starting_the_recording_again_does_not_move_the_furthest_moment_back(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    for _ in range(5):
        Observation().run(session_factory)

    with session_factory.begin() as session:
        for printer in session.scalars(select(Printer)):
            printer.provider_state = {}

    Observation().run(session_factory)
    demo = _printer(session_factory, "replay-bench")

    with session_factory() as session:
        furthest = printers.furthest_moment(session, demo.id)

    assert furthest.isoformat() == "2026-01-15T17:21:00+00:00"


def test_looks_are_counted_at_the_step_the_recording_is_at(
    session_factory: sessionmaker[Session],
    others: Others,
    replay_requests: list[httpx.Request],
) -> None:
    for _ in range(5):
        Observation().run(session_factory)

    demo = _printer(session_factory, "replay-bench")
    furthest = demo.last_observed_at
    assert demo.clock_at is not None
    earlier_step = demo.clock_at - timedelta(minutes=10)

    # What going back in the recording does to the clock.
    with session_factory.begin() as session:
        session.get_one(Printer, demo.id).clock_at = earlier_step

    # The worker is down for a while: "now" runs on, the step does not.
    _add_silence(session_factory, timedelta(minutes=2))

    with session_factory() as session:
        [running] = printers.active_attempts(session)

        assert printer_clock.look_time(session, running) == earlier_step
        assert printers.furthest_moment(session, demo.id) == furthest


@pytest.mark.parametrize(
    "clock", [printers.present_moment, printers.current_step_moment, printers.furthest_moment]
)
def test_n7_a_real_printer_follows_the_real_clock(
    session_factory: sessionmaker[Session],
    others: Others,
    monkeypatch: pytest.MonkeyPatch,
    clock: Callable[[Session, UUID], object],
) -> None:
    # The status was stored seconds after it arrived, because the camera was read in between.
    late = look(0).model_copy(update={"observed_at": utc_now() - timedelta(seconds=9)})
    printer = ScriptedPrinter(next_look=late)
    spec = registry.PrinterSpec("scripted", printer.describe(), lambda state: printer)
    monkeypatch.setattr(registry, "PROVIDERS", (lambda *_: [spec],))
    Observation().run(session_factory)
    printer_id = _printer(session_factory, "scripted").id

    before = utc_now()

    with session_factory() as session:
        now = clock(session, printer_id)

    assert before <= now <= utc_now()  # type: ignore[operator]


@pytest.mark.parametrize("state", [SignalState.UNAVAILABLE, SignalState.PERMISSION_DENIED])
def test_an_answer_without_a_status_is_no_successful_connection(
    bench: Bench, others: Others, state: SignalState
) -> None:
    refused = look(0, None).model_copy(update={"status": Reading(state=state)})

    bench.see(refused)
    assert _printer(bench.factory, "scripted").last_success_at is None

    bench.see(look(10))
    connected = _printer(bench.factory, "scripted").last_success_at
    assert connected is not None

    # A refusal between a failure and the recovery does not hide that the link was lost.
    bench.see(RuntimeError("synthetic"))
    bench.see(refused.model_copy(update={"observation_key": "later"}))
    lost = _printer(bench.factory, "scripted")
    assert (lost.last_success_at, lost.reconnect_count) == (connected, 0)

    bench.see(look(20))
    assert _printer(bench.factory, "scripted").reconnect_count == 1


def test_a_stopping_worker_hangs_up_on_every_printer(
    session_factory: sessionmaker[Session], others: Others, monkeypatch: pytest.MonkeyPatch
) -> None:
    closed = []

    class Connected(ScriptedPrinter):
        def close(self) -> None:
            closed.append(self)
            raise RuntimeError("synthetic")

    connections = [Connected(next_look=look(0)), Connected(next_look=look(0))]
    specs = [
        registry.PrinterSpec(f"printer-{number}", item.describe(), lambda state, item=item: item)  # type: ignore[misc]
        for number, item in enumerate(connections)
    ]
    monkeypatch.setattr(registry, "PROVIDERS", (lambda *_: specs,))
    at_exit: list[Callable[[], None]] = []
    monkeypatch.setattr(atexit, "register", at_exit.append)

    worker = JobRegistry()
    jobs.register(worker)
    worker.loops[0].run(session_factory)
    assert closed == []

    for hang_up in at_exit:
        hang_up()

    assert closed == connections
