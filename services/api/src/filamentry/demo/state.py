"""The one row that says whether the demo data is loaded, and what other modules may know of it."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from filamentry.core import demo_port
from filamentry.core.clock import utc_now
from filamentry.core.jobs import Job, JobStatus
from filamentry.demo.library_data import MODELS
from filamentry.demo.models import SINGLE_ROW, DemoStateRow
from filamentry.library.demo_removal import Shared

DIDNT_LOAD = "Something went wrong on the server. Your own things are unchanged."


class DemoStatus(StrEnum):
    NONE = "none"
    LOADING = "loading"
    LOADED = "loaded"


@dataclass(frozen=True)
class DemoProgress:
    status: DemoStatus
    models_done: int
    models_total: int
    # Why the last load failed. None: it didn't.
    problem: str | None
    differences: tuple[str, ...]


def lock_demo(session: Session) -> None:
    """Loading and removing wait for each other, and two of the same too."""
    session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended("demo", 0))))


def lock_row(session: Session) -> DemoStateRow:
    session.flush()
    session.execute(
        insert(DemoStateRow)
        .values(id=SINGLE_ROW, state=DemoStatus.NONE, models_done=0, differences=[], made={})
        .on_conflict_do_nothing(index_elements=[DemoStateRow.id])
    )

    return session.scalars(
        select(DemoStateRow).with_for_update().execution_options(populate_existing=True)
    ).one()


def read_progress(session: Session) -> DemoProgress:
    row = session.get(DemoStateRow, SINGLE_ROW)

    if row is None:
        return DemoProgress(DemoStatus.NONE, 0, len(MODELS), None, ())

    status = DemoStatus(row.state)
    problem = row.problem

    if status is DemoStatus.LOADING and _is_job_over(session, row.job_id):
        # The job was given up before it could say so itself, such as after too many restarts.
        status = DemoStatus.NONE
        problem = DIDNT_LOAD

    return DemoProgress(
        status=status,
        models_done=row.models_done,
        models_total=len(MODELS),
        problem=problem,
        differences=tuple(row.differences),
    )


def _is_job_over(session: Session, job_id: UUID | None) -> bool:
    status = session.scalar(select(Job.status).where(Job.id == job_id))

    return status not in (JobStatus.QUEUED, JobStatus.RUNNING)


def mark_loaded(session: Session, made: Shared, differences: list[str]) -> None:
    row = lock_row(session)
    row.state = DemoStatus.LOADED
    row.models_done = len(MODELS)
    row.job_id = None
    row.problem = None
    row.loaded_at = utc_now()
    row.removed_at = None
    row.differences = differences
    row.made = _as_stored(made)
    session.flush()


def mark_removed(session: Session) -> None:
    row = lock_row(session)
    row.state = DemoStatus.NONE
    row.models_done = 0
    row.problem = None
    row.loaded_at = None
    row.removed_at = utc_now()
    row.differences = []
    row.made = {}
    session.flush()


def made_by_loading(row: DemoStateRow) -> Shared:
    def ids(name: str) -> frozenset[UUID]:
        return frozenset(UUID(one) for one in row.made.get(name, ()))

    return Shared(
        tag_names=ids("tag_names"),
        collections=ids("collections"),
        saved_searches=ids("saved_searches"),
    )


def _as_stored(made: Shared) -> dict[str, Any]:
    return {
        "tag_names": sorted(str(one) for one in made.tag_names),
        "collections": sorted(str(one) for one in made.collections),
        "saved_searches": sorted(str(one) for one in made.saved_searches),
    }


class _Port:
    def now(self, session: Session) -> demo_port.DemoNow | None:
        row = session.get(DemoStateRow, SINGLE_ROW)

        # A first load that hasn't finished says nothing yet.
        if row is None or (row.loaded_at is None and row.removed_at is None):
            return None

        return demo_port.DemoNow(
            is_loaded=row.state == DemoStatus.LOADED, may_play_recording=row.removed_at is None
        )


# ``modules.py`` imports this module in the API and in the worker.
demo_port.connect(_Port())
