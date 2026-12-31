"""Loading the demo data in the background: asked for in one transaction, done in another.

All or nothing: every record is stored in one transaction, so a failure or a restart of the server
leaves nothing behind. Only the progress is stored apart, to be read meanwhile. Files that were
written before a failure have no record and do no harm: the next load writes the same ones.
"""

import errno
import logging
from typing import Any

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from filamentry.core.database import unit_of_work
from filamentry.core.disk import require_space
from filamentry.core.errors import ConflictError, DomainError, is_database_disk_full
from filamentry.core.jobs import JobContext, enqueue, is_lost_run
from filamentry.demo import history
from filamentry.demo.models import DemoStateRow
from filamentry.demo.seed import Loaded, load_demo
from filamentry.demo.state import DIDNT_LOAD, DemoStatus, lock_row, read_progress
from filamentry.library import demo_removal as library
from filamentry.spools import demo_removal as spools

logger = logging.getLogger(__name__)

LOAD_JOB = "demo.load"
_DISK_IS_FULL = "The disk is full. Free some space and try again. Your own things are unchanged."


def request_load(session: Session, *, is_part_of_setup: bool = False) -> None:
    """In the caller's transaction, so closing the page doesn't stop it. Asked for again while it
    is loading, it changes nothing."""
    row = lock_row(session)
    now = read_progress(session)

    if now.status is DemoStatus.LOADING:
        return

    if now.status is DemoStatus.LOADED:
        raise ConflictError("The demo data is loaded already.", code="demo_already_loaded")

    # Setting up goes on without room for the samples: the job then says why they aren't there.
    if not is_part_of_setup:
        require_space()

    row.state = DemoStatus.LOADING
    row.models_done = 0
    row.problem = None
    row.job_id = enqueue(session, LOAD_JOB, {"is_part_of_setup": is_part_of_setup})
    session.flush()


def load_job(context: JobContext, payload: dict[str, Any]) -> None:
    try:
        load(context.session_factory, is_part_of_setup=payload["is_part_of_setup"])
    except Exception as failure:
        # The worker or the database went away: that says nothing about the demo data.
        if is_lost_run(failure):
            raise

        logger.error("The demo data didn't load (%s)", type(failure).__name__)
        _note_failure(context.session_factory, _in_words(failure))


def load(factory: sessionmaker[Session] | None = None, *, is_part_of_setup: bool = False) -> Loaded:
    """Now, instead of in the background: the job and ``python -m filamentry.demo``."""
    require_space()

    with unit_of_work(factory) as session:
        loaded = load_demo(session, lambda done: _note_progress(factory, done))

        # The entry about setting up tells of it already.
        if loaded is Loaded.LOADED and not is_part_of_setup:
            models = library.count_demo(session)
            history.record_loaded(session, models.models, spools.count_demo(session).spools)

    return loaded


def _note_progress(factory: sessionmaker[Session] | None, done: int) -> None:
    with unit_of_work(factory) as session:
        session.execute(
            update(DemoStateRow)
            .where(DemoStateRow.state == DemoStatus.LOADING)
            .values(models_done=done)
        )


def _note_failure(factory: sessionmaker[Session], problem: str) -> None:
    with unit_of_work(factory) as session:
        row = lock_row(session)

        if row.state == DemoStatus.LOADING:
            row.state = DemoStatus.NONE
            row.models_done = 0
            row.job_id = None
            row.problem = problem


def _in_words(failure: Exception) -> str:
    is_full = isinstance(failure, OSError) and failure.errno == errno.ENOSPC

    if is_full or is_database_disk_full(failure):
        return _DISK_IS_FULL

    if isinstance(failure, DomainError):
        return _DISK_IS_FULL if failure.code == "disk_full" else failure.detail

    # Its text can hold a path or a value.
    return DIDNT_LOAD
