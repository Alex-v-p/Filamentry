"""A slow job is not a hung one, and a busy lane leaves the printer loop alone."""

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session, sessionmaker

from filamentry import heartbeat, worker
from filamentry.core.database import get_engine, unit_of_work
from filamentry.core.jobs import JobContext, JobHandler, JobRegistry, Lane, LoopTask, enqueue
from filamentry.modules import build_job_registry

pytestmark = pytest.mark.postgres

MAX_SILENCE_S = 0.5
PATIENCE_S = 10


@pytest.fixture(autouse=True)
def short_patience(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(heartbeat, "FOLDER", tmp_path / "beats")
    monkeypatch.setattr(worker, "LANE_MAX_SILENCE_S", MAX_SILENCE_S)
    heartbeat.reset()


@pytest.fixture
def stopping() -> Iterator[threading.Event]:
    event = threading.Event()
    yield event
    event.set()


def _start(target: Callable[..., None], *args: Any) -> threading.Thread:
    thread = threading.Thread(target=target, args=args, daemon=True)
    thread.start()

    return thread


def _start_lane(
    factory: sessionmaker[Session], handler: JobHandler, stopping: threading.Event
) -> threading.Thread:
    registry = JobRegistry()
    registry.handler("test.long", handler, Lane.BACKGROUND)

    with unit_of_work(factory) as session:
        enqueue(session, "test.long", {})

    heartbeat.beat("jobs-background", MAX_SILENCE_S)

    return _start(worker._run_jobs, factory, registry, Lane.BACKGROUND, stopping)


def test_a_long_job_that_reports_progress_is_alive_and_the_printer_is_still_watched(
    session_factory: sessionmaker[Session], stopping: threading.Event
) -> None:
    silent: list[str] = []
    printer_rounds: list[int] = []
    finished = threading.Event()

    def long_job(job: JobContext, _: dict[str, Any]) -> None:
        for _step in range(15):
            time.sleep(MAX_SILENCE_S / 5)
            job.checkpoint()
            silent.extend(heartbeat.silent_parts())

        finished.set()

    task = LoopTask("printer", 0.05, lambda _: printer_rounds.append(1), max_run_s=MAX_SILENCE_S)
    loop = _start(worker._run_loop, session_factory, task, stopping)
    lane = _start_lane(session_factory, long_job, stopping)

    assert finished.wait(PATIENCE_S)
    stopping.set()
    lane.join(PATIENCE_S)
    loop.join(PATIENCE_S)

    assert silent == []
    assert len(printer_rounds) > 5


def test_the_locks_of_all_loops_leave_the_connections_to_the_work(
    session_factory: sessionmaker[Session], stopping: threading.Event
) -> None:
    """Every loop holds its lock for as long as the worker runs, and there are many of them."""
    tasks = build_job_registry().loops
    rounds = [threading.Event() for _ in tasks]

    def one_round(ran: threading.Event) -> Callable[[sessionmaker[Session]], None]:
        return lambda _: ran.set()

    loops = [
        _start(
            worker._run_loop,
            session_factory,
            LoopTask(task.name, 0.05, one_round(ran), max_run_s=MAX_SILENCE_S),
            stopping,
        )
        for task, ran in zip(tasks, rounds, strict=True)
    ]

    assert all(ran.wait(PATIENCE_S) for ran in rounds)
    held = get_engine().pool.checkedout()  # type: ignore[attr-defined]
    stopping.set()

    for loop in loops:
        loop.join(PATIENCE_S)

    assert held == 0


def test_a_job_without_any_progress_is_noticed(
    session_factory: sessionmaker[Session], stopping: threading.Event
) -> None:
    let_go = threading.Event()

    def hung_job(job: JobContext, _: dict[str, Any]) -> None:
        job.checkpoint()
        let_go.wait(PATIENCE_S)

    lane = _start_lane(session_factory, hung_job, stopping)
    deadline = time.monotonic() + PATIENCE_S

    while not heartbeat.silent_parts() and time.monotonic() < deadline:
        time.sleep(0.05)

    noticed = heartbeat.silent_parts()
    stopping.set()
    let_go.set()
    lane.join(PATIENCE_S)

    assert noticed == ["jobs-background"]
