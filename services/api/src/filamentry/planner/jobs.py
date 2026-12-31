"""Background work of the planner module: calculating plans and following the accepted one."""

from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.clock import utc_now
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import JobContext, JobRegistry, Lane, LoopTask, forget_done
from filamentry.planner.builds import following
from filamentry.planner.calculating.run import CALCULATE_JOB, calculate_job
from filamentry.planner.follow.round import follow_plan
from filamentry.planner.listening import (
    FOLLOW_JOB,
    PARTS_JOB,
    REVISION_JOB,
    read_parts_payload,
)

# For what nobody announces: time that passes, a start that didn't happen.
FOLLOW_INTERVAL_S = 60
# While something prints there is such a job every minute, and nobody looks at one again.
_KEEP_FOLLOWED = timedelta(days=1)


def register(registry: JobRegistry) -> None:
    registry.handler(CALCULATE_JOB, calculate_job, Lane.PLANNING)
    # Not in the lane of the solver: a change has to be heard while a calculation runs.
    registry.handler(FOLLOW_JOB, follow_job)
    registry.handler(REVISION_JOB, follow_revision_job)
    registry.handler(PARTS_JOB, follow_parts_job)
    registry.loop(LoopTask("planner.follow", FOLLOW_INTERVAL_S, follow_every_minute))


def follow_job(context: JobContext, _: dict[str, Any]) -> None:
    follow_plan(context.session_factory)


def follow_every_minute(factory: sessionmaker[Session]) -> None:
    """The work itself, without a job: that would leave a row in the database every minute."""
    with unit_of_work(factory) as session:
        forget_done(session, FOLLOW_JOB, before=utc_now() - _KEEP_FOLLOWED)

    follow_plan(factory)


def follow_revision_job(context: JobContext, payload: dict[str, Any]) -> None:
    with unit_of_work(context.session_factory) as session:
        following.follow_revision(session, UUID(payload["part_id"]))


def follow_parts_job(context: JobContext, payload: dict[str, Any]) -> None:
    with unit_of_work(context.session_factory) as session:
        following.follow_edit(session, read_parts_payload(payload))
