from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import (
    Job,
    JobContext,
    JobRegistry,
    JobStatus,
    PermanentJobError,
    enqueue,
    request_cancel,
    run_next_job,
)

pytestmark = pytest.mark.postgres

Factory = sessionmaker[Session]


def _registry(handler: Any) -> JobRegistry:
    registry = JobRegistry()
    registry.handler("test.work", handler)

    return registry


def _add(factory: Factory, **options: Any) -> UUID:
    with unit_of_work(factory) as session:
        return enqueue(session, "test.work", {"n": 1}, **options)


def _load(factory: Factory, job_id: UUID) -> Job:
    with factory() as session:
        return session.execute(select(Job).where(Job.id == job_id)).scalar_one()


def test_a_job_runs_once(session_factory: Factory) -> None:
    seen: list[dict[str, Any]] = []
    registry = _registry(lambda _, payload: seen.append(payload))
    job_id = _add(session_factory)

    assert run_next_job(session_factory, registry) is True
    assert run_next_job(session_factory, registry) is False
    assert seen == [{"n": 1}]
    assert _load(session_factory, job_id).status == JobStatus.SUCCEEDED


def test_an_active_job_absorbs_a_duplicate(session_factory: Factory) -> None:
    first = _add(session_factory, dedupe_key="same")

    assert _add(session_factory, dedupe_key="same") == first

    run_next_job(session_factory, _registry(lambda *_: None))

    assert _add(session_factory, dedupe_key="same") != first


def test_a_failure_is_retried_later_and_then_stays_inspectable(session_factory: Factory) -> None:
    def fail(_: JobContext, __: dict[str, Any]) -> None:
        raise RuntimeError("no luck")

    job_id = _add(session_factory, max_attempts=2)
    run_next_job(session_factory, _registry(fail))
    waiting = _load(session_factory, job_id)

    assert waiting.status == JobStatus.QUEUED
    assert waiting.run_after > utc_now()

    with unit_of_work(session_factory) as session:
        session.execute(update(Job).values(run_after=utc_now()))
    run_next_job(session_factory, _registry(fail))
    failed = _load(session_factory, job_id)

    assert failed.status == JobStatus.FAILED
    assert failed.error == "RuntimeError: no luck"


def test_a_permanent_failure_is_not_retried(session_factory: Factory) -> None:
    def refuse(_: JobContext, __: dict[str, Any]) -> None:
        raise PermanentJobError("The file is corrupt.")

    job_id = _add(session_factory)
    run_next_job(session_factory, _registry(refuse))

    assert _load(session_factory, job_id).status == JobStatus.FAILED


def test_a_job_of_a_dead_worker_runs_again(session_factory: Factory) -> None:
    job_id = _add(session_factory)

    with unit_of_work(session_factory) as session:
        session.execute(
            update(Job).values(
                status=JobStatus.RUNNING,
                attempts=1,
                lease_until=utc_now() - timedelta(seconds=1),
            )
        )

    assert run_next_job(session_factory, _registry(lambda *_: None)) is True
    assert _load(session_factory, job_id).attempts == 2


def test_cancelling_stops_waiting_and_running_jobs(session_factory: Factory) -> None:
    waiting = _add(session_factory)

    with unit_of_work(session_factory) as session:
        assert request_cancel(session, waiting) is True
        assert request_cancel(session, waiting) is False

    def cancelled_halfway(context: JobContext, _: dict[str, Any]) -> None:
        with unit_of_work(session_factory) as session:
            request_cancel(session, context.job_id)
        context.checkpoint()
        raise AssertionError("must stop at the checkpoint")

    running = _add(session_factory)
    run_next_job(session_factory, _registry(cancelled_halfway))

    assert _load(session_factory, waiting).status == JobStatus.CANCELLED
    assert _load(session_factory, running).status == JobStatus.CANCELLED
