"""Background work of the ai module."""

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import (
    ask,
    detection,
    detection_schedule,
    retention,
    runs,
    service,
    suggestions,
    trials,
)
from filamentry.ai.contracts import Feature, ProviderKind, RunStatus
from filamentry.ai.models import Run, Trial
from filamentry.ai.providers.base import AiError
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job, JobRegistry, JobStatus, Lane, LoopTask
from filamentry.core.settings import get_settings

HEALTH_INTERVAL_S = 60
LOOK_INTERVAL_S = 5
HOUSEKEEPING_INTERVAL_S = 300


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


def close_orphaned_trials(factory: sessionmaker[Session]) -> None:
    """The same for a trial, which would otherwise stay queued and refuse to start again."""
    with unit_of_work(factory) as session:
        orphans = session.execute(
            select(Trial)
            .join(Job, Job.id == Trial.job_id)
            .where(
                Trial.status == trials.QUEUED,
                Job.status.in_([JobStatus.FAILED, JobStatus.CANCELLED]),
            )
            .with_for_update(of=Trial)
        ).scalars()

        for trial in orphans:
            trials.fail(session, trial, "It stopped unexpectedly. It can be started again.")


def clean_up(factory: sessionmaker[Session]) -> None:
    retention.remove_old_frames(factory)
    close_orphaned_runs(factory)
    close_orphaned_trials(factory)


def register(registry: JobRegistry) -> None:
    """Adds this module's job handlers and loops."""
    registry.handler(runs.JOB_KIND[Feature.ASK], ask.execute, Lane.ASK)
    registry.handler(runs.JOB_KIND[Feature.TAGS], suggestions.execute, Lane.BACKGROUND)
    registry.handler(runs.JOB_KIND[Feature.SUMMARIES], suggestions.execute, Lane.BACKGROUND)
    registry.handler(detection.JOB_KIND, detection.execute, Lane.DETECTION)
    registry.handler(trials.JOB_KIND, trials.execute, Lane.BACKGROUND)
    registry.loop(LoopTask("ai.health", HEALTH_INTERVAL_S, watch_health))
    registry.loop(LoopTask("ai.generate", HEALTH_INTERVAL_S, suggestions.generate_missing))
    registry.loop(LoopTask("ai.detection", LOOK_INTERVAL_S, detection_schedule.schedule_looks))
    registry.loop(LoopTask("ai.cleanup", HOUSEKEEPING_INTERVAL_S, clean_up))
