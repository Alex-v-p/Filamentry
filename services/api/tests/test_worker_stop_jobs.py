"""Which worker holds a job, and what the end of a worker costs the job."""

import threading
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core import jobs
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import (
    MAX_LOST_RUNS,
    Job,
    JobCancelled,
    JobContext,
    JobHandler,
    JobRegistry,
    JobReleased,
    JobStatus,
    enqueue,
    run_next_job,
)

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]

PATIENCE_S = 10


class _Killed(BaseException):
    """Ends a run the way a kill does: nothing is written down afterwards."""


def _registry(handler: JobHandler) -> JobRegistry:
    registry = JobRegistry()
    registry.handler("test.work", handler)

    return registry


def _add(factory: Factory) -> UUID:
    with unit_of_work(factory) as session:
        return enqueue(session, "test.work", {}, max_attempts=2)


def _load(factory: Factory, job_id: UUID) -> Job:
    with factory() as session:
        return session.execute(select(Job).where(Job.id == job_id)).scalar_one()


def _end_lease(factory: Factory) -> None:
    with unit_of_work(factory) as session:
        session.execute(update(Job).values(lease_until=utc_now() - timedelta(seconds=1)))


def _in_background(run: Callable[[], object]) -> threading.Thread:
    thread = threading.Thread(target=run, daemon=True)
    thread.start()

    return thread


def _kill(*_: Any) -> None:
    raise _Killed


def _be_killed(factory: Factory) -> None:
    with pytest.raises(_Killed):
        run_next_job(factory, _registry(_kill))

    _end_lease(factory)


def test_a_job_that_kills_every_worker_ends(session_factory: Factory) -> None:
    job_id = _add(session_factory)

    for _ in range(MAX_LOST_RUNS):
        _be_killed(session_factory)

    assert run_next_job(session_factory, _registry(_kill)) is False

    job = _load(session_factory, job_id)
    assert (job.status, job.attempts) == (JobStatus.FAILED, 0)
    assert job.ended_by_worker_stops


def test_a_run_that_ends_in_order_forgets_the_lost_ones(session_factory: Factory) -> None:
    job_id = _add(session_factory)

    for _ in range(MAX_LOST_RUNS - 1):
        _be_killed(session_factory)

    def hand_back(*_: Any) -> None:
        raise JobReleased

    run_next_job(session_factory, _registry(hand_back))
    _be_killed(session_factory)

    assert run_next_job(session_factory, _registry(lambda *_: None)) is True
    assert _load(session_factory, job_id).status == JobStatus.SUCCEEDED


def test_a_long_job_without_checkpoints_stays_with_its_worker(
    session_factory: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    lease_s = 1.0
    monkeypatch.setattr(jobs, "LEASE_DURATION", timedelta(seconds=lease_s))
    runs: list[int] = []
    started = threading.Event()

    def long_job(*_: Any) -> None:
        runs.append(1)
        started.set()
        time.sleep(lease_s * 2)

    job_id = _add(session_factory)
    registry = _registry(long_job)
    first_worker = _in_background(lambda: run_next_job(session_factory, registry))
    assert started.wait(PATIENCE_S)

    while first_worker.is_alive():
        run_next_job(session_factory, registry)
        time.sleep(0.05)

    assert runs == [1]
    assert _load(session_factory, job_id).status == JobStatus.SUCCEEDED


def test_a_worker_that_lost_its_job_cannot_disturb_the_new_run(session_factory: Factory) -> None:
    """For example a computer that slept: its worker wakes up after another took over."""
    job_id = _add(session_factory)
    woken_up_too_late: list[bool] = []

    def sleep_through_the_lease(context: JobContext, _: dict[str, Any]) -> None:
        _end_lease(session_factory)
        assert run_next_job(session_factory, _registry(lambda *_: None)) is True

        try:
            context.checkpoint()
        except JobCancelled:
            woken_up_too_late.append(True)
            raise

    run_next_job(session_factory, _registry(sleep_through_the_lease))

    assert woken_up_too_late == [True]
    assert _load(session_factory, job_id).status == JobStatus.SUCCEEDED


def test_progress_is_reported_and_stops_the_job_without_a_database(
    session_factory: Factory,
) -> None:
    signs_of_life: list[int] = []
    context = JobContext(
        job_id=_add(session_factory),
        attempt=1,
        lease_token=UUID(int=0),
        session_factory=sessionmaker(),
        is_stopping=lambda: len(signs_of_life) > 1,
        on_progress=lambda: signs_of_life.append(1),
    )

    context.report_progress()

    with pytest.raises(JobReleased):
        context.report_progress()
