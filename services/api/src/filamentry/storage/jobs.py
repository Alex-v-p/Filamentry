"""Background work of the storage module."""

from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import unit_of_work
from filamentry.core.jobs import JobRegistry, LoopTask
from filamentry.storage import clearing, health, usage
from filamentry.storage.contracts import StoredKind

COUNT_INTERVAL_S = 3600
# Walking a large library on a slow disk.
COUNT_MAX_RUN_S = 1800
PREVIEWS_INTERVAL_S = 300
WATCH_INTERVAL_S = 30


def make_previews_again(factory: sessionmaker[Session]) -> None:
    with unit_of_work(factory) as session:
        clearing.make_previews_again(session)
        # They come back within minutes, and the page shouldn't say "0 MB" for an hour.
        usage.count(session, [StoredKind.PREVIEWS])


def register(registry: JobRegistry) -> None:
    """Adds this module's job handlers and loops."""
    registry.loop(
        LoopTask(
            "storage.count", COUNT_INTERVAL_S, usage.count_everything, max_run_s=COUNT_MAX_RUN_S
        )
    )
    registry.loop(LoopTask("storage.previews", PREVIEWS_INTERVAL_S, make_previews_again))
    registry.loop(LoopTask("storage.watch", WATCH_INTERVAL_S, health.watch))
