"""Background work of the planner module: calculating plans and following the accepted one."""

from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import unit_of_work
from filamentry.core.jobs import JobContext, JobRegistry, Lane, LoopTask
from filamentry.planner.calculating.run import CALCULATE_JOB, calculate_job
from filamentry.planner.follow.round import follow_plan
from filamentry.planner.listening import FOLLOW_JOB, queue_follow

# For what nobody announces: time that passes, a start that didn't happen.
FOLLOW_INTERVAL_S = 60


def register(registry: JobRegistry) -> None:
    registry.handler(CALCULATE_JOB, calculate_job, Lane.PLANNING)
    # Not in the lane of the solver: a change has to be heard while a calculation runs.
    registry.handler(FOLLOW_JOB, follow_job)
    registry.loop(LoopTask("planner.follow", FOLLOW_INTERVAL_S, follow_every_minute))


def follow_job(context: JobContext, _: dict[str, Any]) -> None:
    follow_plan(context.session_factory)


def follow_every_minute(factory: sessionmaker[Session]) -> None:
    with unit_of_work(factory) as session:
        queue_follow(session)
