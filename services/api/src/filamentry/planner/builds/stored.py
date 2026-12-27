"""Finding and locking projects, and their names.

The order of the locks is in docs/architecture/README.md, "Plans".
"""

from collections.abc import Collection
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from filamentry.activity.contracts import LinkedItem, NamePart
from filamentry.core.clock import utc_now
from filamentry.core.errors import ConflictError, NotFoundError
from filamentry.library import service as library
from filamentry.planner.models import ProjectRow, RunRow
from filamentry.planner.plan_contracts import PlanState
from filamentry.planner.plan_models import PlanRow, PlanRunRow
from filamentry.printer import service as printer
from filamentry.printer.contracts import SourceKind

OPEN = "open"
FINISHED = "finished"
STOPPED = "stopped"


def find_project(session: Session, project_id: UUID) -> ProjectRow:
    project = session.get(ProjectRow, project_id, populate_existing=True)

    if project is None:
        raise NotFoundError("This project does not exist.")

    return project


def lock_projects(session: Session, project_ids: Collection[UUID]) -> dict[UUID, ProjectRow]:
    """In ID order, as everywhere."""
    wanted = set(project_ids)
    session.flush()
    rows = session.scalars(
        select(ProjectRow)
        .where(ProjectRow.id.in_(wanted))
        .order_by(ProjectRow.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()

    if len(rows) != len(wanted):
        raise NotFoundError("This project does not exist.")

    return {row.id: row for row in rows}


def require_open(project: ProjectRow) -> None:
    if project.state != OPEN:
        raise ConflictError("This project isn't open any more.", code="not_open")


def model_names(session: Session, model_ids: Collection[UUID]) -> dict[UUID, str]:
    """A model that was deleted is left out."""
    return {
        model.id: model.name for model in library.model_summaries(session, sorted(set(model_ids)))
    }


def item_of(session: Session, project: ProjectRow) -> LinkedItem | NamePart:
    """What the history calls a project: the model that is built."""
    name = model_names(session, [project.model_id]).get(project.model_id)

    if name is None:
        return NamePart("a deleted model")

    return LinkedItem("model", project.model_id, name)


def clock_of(session: Session, *, is_demo: bool) -> datetime:
    """The time in which the prints of such a project are told: a recording has its own."""
    source = printer.source_state(session)

    return source.now if is_demo and source.kind is SourceKind.DEMO else utc_now()


def is_demo_project(session: Session, project_id: UUID) -> bool:
    """Its prints say it: that was decided when they were made."""
    is_demo = session.scalar(select(RunRow.is_demo).where(RunRow.project_id == project_id).limit(1))

    return bool(is_demo)


def has_accepted_plan(session: Session) -> bool:
    found = session.scalar(select(PlanRow.id).where(PlanRow.state == PlanState.ACCEPTED))

    return found is not None


def runs_in_accepted_plan(session: Session) -> set[UUID]:
    """The planned prints with a place in it, started ones too."""
    return set(
        session.scalars(
            select(PlanRunRow.run_id)
            .join(PlanRow, PlanRow.id == PlanRunRow.plan_id)
            .where(PlanRow.state == PlanState.ACCEPTED, PlanRunRow.place.is_not(None))
        )
    )
