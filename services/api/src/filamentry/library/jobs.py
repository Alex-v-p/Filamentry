"""Background work of the library module."""

from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.jobs import JobRegistry, Lane, LoopTask
from filamentry.library import originals, storage


def _remove_abandoned_uploads(_: sessionmaker[Session]) -> None:
    storage.remove_abandoned_uploads()


def register(registry: JobRegistry) -> None:
    """Adds this module's job handlers and loops."""
    registry.handler(originals.REMOVE_JOB, originals.remove_job, Lane.BACKGROUND)
    registry.loop(
        LoopTask(
            name="library.remove_abandoned_uploads",
            interval_s=3600,
            run=_remove_abandoned_uploads,
        )
    )
