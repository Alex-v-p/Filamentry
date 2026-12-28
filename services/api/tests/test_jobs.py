from concurrent.futures import ThreadPoolExecutor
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
    JobGivesWay,
    JobRegistry,
    JobStatus,
    Lane,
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


def test_normal_background_work_runs_before_an_older_comparison_and_while_it_yields(
    session_factory: Factory,
) -> None:
    order: list[str] = []
    registry = JobRegistry()

    def compare(job: JobContext, _payload: dict[str, Any]) -> None:
        order.append("comparison")
        if order.count("comparison") == 1:
            with unit_of_work(session_factory) as session:
                enqueue(session, "test.tags", {})
            assert job.has_priority_work()
            raise JobGivesWay

    registry.handler("test.comparison", compare, Lane.BACKGROUND, priority=1)
    registry.handler("test.tags", lambda *_: order.append("tags"), Lane.BACKGROUND)

    with unit_of_work(session_factory) as session:
        enqueue(session, "test.comparison", {}, run_after=utc_now() - timedelta(seconds=1))
        enqueue(session, "test.tags", {})

    while run_next_job(session_factory, registry, lane=Lane.BACKGROUND):
        pass

    assert order == ["tags", "comparison", "tags", "comparison"]


def test_a_waiting_job_absorbs_a_duplicate(session_factory: Factory) -> None:
    first = _add(session_factory, dedupe_key="same")

    assert _add(session_factory, dedupe_key="same") == first


def test_a_request_during_the_run_is_done_afterwards(session_factory: Factory) -> None:
    follow_ups: list[UUID] = []
    ran_too_early: list[bool] = []
    idle = _registry(lambda *_: None)

    def request_again(_: JobContext, __: dict[str, Any]) -> None:
        follow_ups.append(_add(session_factory, dedupe_key="same"))
        ran_too_early.append(run_next_job(session_factory, idle))

    first = _add(session_factory, dedupe_key="same")
    run_next_job(session_factory, _registry(request_again))

    assert follow_ups != [first]
    assert ran_too_early == [False]
    assert run_next_job(session_factory, idle) is True
    assert _load(session_factory, follow_ups[0]).status == JobStatus.SUCCEEDED


def test_a_retry_gives_way_to_a_newer_request(session_factory: Factory) -> None:
    def request_again_and_fail(_: JobContext, __: dict[str, Any]) -> None:
        _add(session_factory, dedupe_key="same")
        raise RuntimeError("no luck")

    first = _add(session_factory, dedupe_key="same")
    run_next_job(session_factory, _registry(request_again_and_fail))

    assert _load(session_factory, first).status == JobStatus.FAILED
    assert run_next_job(session_factory, _registry(lambda *_: None)) is True


def test_a_cancelled_job_that_fails_is_not_retried(session_factory: Factory) -> None:
    def cancelled_then_fails(context: JobContext, _: dict[str, Any]) -> None:
        with unit_of_work(session_factory) as session:
            request_cancel(session, context.job_id)
        raise RuntimeError("no luck")

    job_id = _add(session_factory)
    run_next_job(session_factory, _registry(cancelled_then_fails))

    assert _load(session_factory, job_id).status == JobStatus.CANCELLED


def test_a_stopping_worker_hands_the_job_back_without_using_an_attempt(
    session_factory: Factory,
) -> None:
    job_id = _add(session_factory, max_attempts=1)
    place = _load(session_factory, job_id).run_after
    registry = _registry(lambda context, _: context.checkpoint())
    run_next_job(session_factory, registry, is_stopping=lambda: True)
    released = _load(session_factory, job_id)

    # It also keeps its place: what was added later doesn't go first.
    assert (released.status, released.attempts) == (JobStatus.QUEUED, 0)
    assert released.run_after == place
    assert run_next_job(session_factory, registry) is True
    assert _load(session_factory, job_id).status == JobStatus.SUCCEEDED


def test_two_workers_never_take_the_same_job(session_factory: Factory) -> None:
    seen: list[int] = []

    with unit_of_work(session_factory) as session:
        for number in range(20):
            enqueue(session, "test.work", {"n": number})

    registry = _registry(lambda _, payload: seen.append(payload["n"]))

    def work() -> None:
        while run_next_job(session_factory, registry):
            pass

    with ThreadPoolExecutor(4) as pool:
        for future in [pool.submit(work) for _ in range(4)]:
            future.result()

    assert sorted(seen) == list(range(20))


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
    assert failed.error is not None
    assert "RuntimeError" in failed.error
    assert "no luck" not in failed.error


def test_a_permanent_failure_is_not_retried(session_factory: Factory) -> None:
    def refuse(_: JobContext, __: dict[str, Any]) -> None:
        raise PermanentJobError("Damaged at \x00.")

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
    assert _load(session_factory, job_id).attempts == 1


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


def test_an_absorbed_request_holds_the_job_until_its_data_is_stored(
    session_factory: Factory,
) -> None:
    registry = _registry(lambda *_: None)
    _add(session_factory, dedupe_key="same")

    with unit_of_work(session_factory) as session:
        enqueue(session, "test.work", {"n": 2}, dedupe_key="same")

        assert run_next_job(session_factory, registry) is False

    assert run_next_job(session_factory, registry) is True
