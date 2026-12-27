"""Background work of the ai module: the node and the runs. Each other part has its ``jobs_*``."""

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import (
    jobs_ask,
    jobs_detection,
    jobs_meaning,
    jobs_tags,
    jobs_trials,
    runs,
    service,
)
from filamentry.ai.contracts import ProviderKind, RunStatus
from filamentry.ai.models import Run
from filamentry.ai.providers.base import AiError
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job, JobRegistry, JobStatus, LoopTask
from filamentry.core.settings import get_settings

HEALTH_INTERVAL_S = 60
HOUSEKEEPING_INTERVAL_S = 300

_PARTS = (jobs_ask, jobs_tags, jobs_meaning, jobs_detection, jobs_trials)


def watch_health(factory: sessionmaker[Session]) -> None:
    if ProviderKind(get_settings().ai_provider) is ProviderKind.OFF:
        return

    state, detail, _ = service.check_health()

    with unit_of_work(factory) as session:
        service.store_health(session, state, detail)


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
    registry.loop(LoopTask("ai.runs_cleanup", HOUSEKEEPING_INTERVAL_S, close_orphaned_runs))

    for part in _PARTS:
        part.register(registry)
