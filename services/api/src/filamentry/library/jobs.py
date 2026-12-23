"""Background work of the library module."""

from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.jobs import JobRegistry, LoopTask
from filamentry.library import storage


def _remove_abandoned_uploads(_: sessionmaker[Session]) -> None:
    storage.remove_abandoned_uploads()


def register(registry: JobRegistry) -> None:
    """Adds this module's job handlers and loops."""
    registry.loop(
        LoopTask(
            name="library.remove_abandoned_uploads",
            interval_s=3600,
            run=_remove_abandoned_uploads,
        )
    )
