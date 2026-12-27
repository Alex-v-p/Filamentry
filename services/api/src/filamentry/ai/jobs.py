"""Background work of the ai module: the node and the runs. Each other part has its ``jobs_*``."""

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.activity.contracts import APP
from filamentry.ai import (
    jobs_ask,
    jobs_detection,
    jobs_meaning,
    jobs_tags,
    jobs_trials,
    node_test,
    runs,
    service,
)
from filamentry.ai.contracts import AiState, RunStatus
from filamentry.ai.models import Health, Run
from filamentry.ai.providers import is_node_set_up
from filamentry.ai.providers.base import AiError
from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job, JobRegistry, JobStatus, LoopTask

HEALTH_INTERVAL_S = 60
HOUSEKEEPING_INTERVAL_S = 300

_PARTS = (jobs_ask, jobs_tags, jobs_meaning, jobs_detection, jobs_trials)


def watch_health(factory: sessionmaker[Session]) -> None:
    """Asks the node whether it answers. With AI off, or without a node, nothing leaves."""
    with unit_of_work(factory) as session:
        if not service.uses_node(session):
            return

    state, detail, _ = service.check_health()

    with unit_of_work(factory) as session:
        service.store_health(session, state, detail)


def end_sample_ai(factory: sessionmaker[Session]) -> None:
    """A node that was set up takes the place of the sample AI for good."""
    if not is_node_set_up():
        return

    with unit_of_work(factory) as session:
        row = service.controls(session, lock=True)

        if row.sample_ai_on:
            row.sample_ai_on = False
            runs.cancel_all(session, APP, runs.StopReason.SAMPLE_AI_OFF, only_sample=True)


class _TestAfterRestart:
    """The models may be others than before the restart, so the node is tested once it answers."""

    def __init__(self) -> None:
        self._started_at = utc_now()

    def run(self, factory: sessionmaker[Session]) -> None:
        with unit_of_work(factory) as session:
            if not service.uses_node(session):
                return

            health = session.get(Health, service.SINGLE_ROW)
            answers = health is not None and health.state in (AiState.READY, AiState.NOT_CONFIGURED)
            tested_at = health.tested_at if health else None

            if not answers or (tested_at is not None and tested_at >= self._started_at):
                return

            provider = service.node_to_test(session)

        report, test = node_test.ask_node(provider)

        with unit_of_work(factory) as session:
            node_test.store(session, report, test)


def clean_up_runs(factory: sessionmaker[Session]) -> None:
    close_orphaned_runs(factory)

    with unit_of_work(factory) as session:
        runs.drop_expired(session)
        runs.forget_questions(session)


def close_orphaned_runs(factory: sessionmaker[Session]) -> None:
    """A run whose job gave up (the worker died, or a bug) must not look busy forever."""
    with unit_of_work(factory) as session:
        orphans = session.execute(
            select(Run, Job.status)
            .join(Job, Job.id == Run.job_id)
            .where(
                Run.status.in_(runs.OPEN),
                Job.status.in_([JobStatus.FAILED, JobStatus.CANCELLED]),
            )
            .with_for_update(of=Run)
        ).all()

        for run, job_status in orphans:
            if job_status == JobStatus.CANCELLED:
                runs.finish(session, run, RunStatus.CANCELLED)
            else:
                error = AiError("The run stopped unexpectedly. It can be retried.")
                runs.finish(session, run, RunStatus.FAILED, error=error)


def register(registry: JobRegistry) -> None:
    """Adds this module's job handlers and loops."""
    registry.loop(LoopTask("ai.health", HEALTH_INTERVAL_S, watch_health))
    registry.loop(LoopTask("ai.runs_cleanup", HOUSEKEEPING_INTERVAL_S, clean_up_runs))
    registry.loop(LoopTask("ai.test", HEALTH_INTERVAL_S, _TestAfterRestart().run))
    registry.loop(LoopTask("ai.sample", HOUSEKEEPING_INTERVAL_S, end_sample_ai))

    for part in _PARTS:
        part.register(registry)
