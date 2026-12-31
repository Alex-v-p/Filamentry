"""Background work of the auth module."""

from sqlalchemy.orm import Session, sessionmaker

from filamentry.auth import service, sessions, setup_keys
from filamentry.core.database import unit_of_work
from filamentry.core.jobs import JobRegistry, LoopTask

# A series of wrong passwords gets its entry when it ends, so this looks every minute.
CLEANUP_INTERVAL_S = 60


def remove_expired(factory: sessionmaker[Session]) -> None:
    """In transactions of their own, so the rows of one are never held while waiting for another."""
    with unit_of_work(factory) as session:
        service.end_quiet_series(session)

    with unit_of_work(factory) as session:
        sessions.delete_expired(session)

    with unit_of_work(factory) as session:
        setup_keys.forget_old_keys(session)


def register(registry: JobRegistry) -> None:
    registry.loop(LoopTask("auth.remove_expired", CLEANUP_INTERVAL_S, remove_expired))
