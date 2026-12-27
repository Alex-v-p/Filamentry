"""Background work for the detection trial."""

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from filamentry.ai import trials
from filamentry.ai.models import Trial
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import Job, JobRegistry, JobStatus, Lane, LoopTask

HOUSEKEEPING_INTERVAL_S = 300


def close_orphaned_trials(factory: sessionmaker[Session]) -> None:
    """A trial whose job gave up would otherwise stay queued and refuse to start again."""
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


def register(registry: JobRegistry) -> None:
    registry.handler(trials.JOB_KIND, trials.execute, Lane.BACKGROUND)
    registry.loop(LoopTask("ai.trials_cleanup", HOUSEKEEPING_INTERVAL_S, close_orphaned_trials))
