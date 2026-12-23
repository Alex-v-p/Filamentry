"""Background work of the auth module."""

from sqlalchemy.orm import Session, sessionmaker

from filamentry.auth import sessions, throttle
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import JobRegistry, LoopTask

CLEANUP_INTERVAL_S = 3600


def remove_expired(factory: sessionmaker[Session]) -> None:
    with unit_of_work(factory) as session:
        sessions.delete_expired(session)
        throttle.delete_old(session)


def register(registry: JobRegistry) -> None:
    registry.loop(LoopTask("auth.remove_expired", CLEANUP_INTERVAL_S, remove_expired))
